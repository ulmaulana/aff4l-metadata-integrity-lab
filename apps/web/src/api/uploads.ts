/**
 * Uploads that bypass the api function (ADR 0005): the api issues a signed
 * upload URL, the browser sends the file there, then the api checks and
 * records it.
 *
 *   1. POST <startPath>           -> {upload_id, upload_url, method, headers, max_bytes, expires_at}
 *   2. <method> <upload_url>      the file, with exactly the returned headers
 *   3. complete(upload_id)        records it: by default POST <completePath(id)>, which
 *                                    answers with the recorded object or an API error
 *                                    naming why it was rejected
 *
 * The upload URL is a Supabase Storage signed URL in production and a local api
 * URL in development; it is accepted only on this origin under /api/ or on the
 * storage origin fixed at build time (VITE_COVERAGE_STORAGE_ORIGIN), the same
 * origins the Content-Security-Policy allows.
 */

import {
  ApiError,
  MissingCsrfTokenError,
  NetworkError,
  apiFetch,
  buildStorageOrigin,
  describeApiError,
  isApiError,
  resolveSignedUrl,
} from "./client";
import { MIB, formatSize } from "../lib/format";
import type { ContainerOut, UploadStart } from "./types";

/** Containers: at most 25 MiB (PRD section 8, coverage_core.limits). */
export const CONTAINER_UPLOAD_LIMIT = 25 * MIB;
/** Screenshot or log of a manual run: at most 5 MiB (apps/api routes/common.py). */
export const EVIDENCE_UPLOAD_LIMIT = 5 * MIB;

/**
 * Why an upload can be refused while the stored files fit: the api reserves
 * the full limit of every started upload until its signed link expires
 * (UsageOut.storage_reserved_bytes).
 */
export const PENDING_UPLOADS_NOTE = `Uploads that were started but not completed count against the storage quota too: each reserves its full limit (${formatSize(CONTAINER_UPLOAD_LIMIT)} for a container, ${formatSize(EVIDENCE_UPLOAD_LIMIT)} for a screenshot or log) until its upload link expires.`;

/** The three steps, named the way an error names the step that failed. */
export type UploadStep = "prepare" | "send" | "check";

export interface UploadProgress {
  sent: number;
  total: number;
}

/** An upload stopped at `step`; `message` says why, in the interface's voice. */
export class UploadFailure extends Error {
  override readonly name = "UploadFailure";
  readonly step: UploadStep;

  constructor(step: UploadStep, message: string, options?: { cause: unknown }) {
    super(message, options);
    this.step = step;
  }
}

export interface UploadTicket {
  uploadId: string;
  url: URL;
  method: "PUT" | "POST";
  headers: Readonly<Record<string, string>>;
  maxBytes: number;
  expiresAt: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Reads the api's upload ticket, rejecting anything that does not match the contract. */
export function parseUploadTicket(
  body: unknown,
  storageOrigin: string = buildStorageOrigin(),
): UploadTicket {
  if (!isRecord(body)) throw new TypeError("The upload ticket is not an object");
  const { upload_id: uploadId, upload_url: rawUrl, method, headers, max_bytes: maxBytes } = body;
  const expiresAt = typeof body.expires_at === "string" ? Date.parse(body.expires_at) : NaN;

  if ((typeof uploadId !== "string" && typeof uploadId !== "number") || String(uploadId) === "") {
    throw new TypeError("The upload ticket has no upload_id");
  }
  if (typeof rawUrl !== "string") throw new TypeError("The upload ticket has no upload_url");
  const upperMethod = typeof method === "string" ? method.toUpperCase() : "";
  if (upperMethod !== "PUT" && upperMethod !== "POST") {
    throw new TypeError("The upload ticket asks for a method other than PUT or POST");
  }
  const requestHeaders: Record<string, string> = {};
  if (headers !== undefined && headers !== null) {
    if (!isRecord(headers)) throw new TypeError("The upload ticket's headers are not an object");
    for (const [name, value] of Object.entries(headers)) {
      if (typeof value !== "string") {
        throw new TypeError("The upload ticket's headers are not all strings");
      }
      requestHeaders[name] = value;
    }
  }
  if (typeof maxBytes !== "number" || !Number.isInteger(maxBytes) || maxBytes <= 0) {
    throw new TypeError("The upload ticket has no valid max_bytes");
  }
  if (Number.isNaN(expiresAt)) throw new TypeError("The upload ticket has no valid expires_at");

  return {
    uploadId: String(uploadId),
    url: resolveSignedUrl(rawUrl, storageOrigin),
    method: upperMethod,
    headers: requestHeaders,
    maxBytes,
    expiresAt,
  };
}

function tooLarge(file: File, limit: number): string {
  return `The file is ${formatSize(file.size, "up")}; the limit is ${formatSize(limit)}.`;
}

/**
 * Sends the file to the signed URL with XMLHttpRequest, which reports upload
 * progress (fetch does not). Cookies go only to this origin, never to storage.
 */
function sendFile(
  ticket: UploadTicket,
  file: File,
  onProgress: ((progress: UploadProgress) => void) | undefined,
  signal: AbortSignal | undefined,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open(ticket.method, ticket.url.href);
    for (const [name, value] of Object.entries(ticket.headers)) {
      request.setRequestHeader(name, value);
    }
    request.upload.onprogress = (event) => {
      onProgress?.({ sent: event.loaded, total: event.lengthComputable ? event.total : file.size });
    };
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) {
        onProgress?.({ sent: file.size, total: file.size });
        resolve();
      } else {
        reject(new UploadFailure("send", `The storage answered HTTP ${String(request.status)}.`));
      }
    };
    request.onerror = () => {
      reject(new UploadFailure("send", "The storage could not be reached."));
    };
    request.onabort = () => {
      reject(new DOMException("The upload was cancelled.", "AbortError"));
    };
    signal?.addEventListener(
      "abort",
      () => {
        request.abort();
      },
      { once: true },
    );
    request.send(file);
  });
}

function apiStepFailure(step: UploadStep, error: unknown): unknown {
  if (error instanceof DOMException && error.name === "AbortError") return error;
  if (error instanceof MissingCsrfTokenError) {
    return new UploadFailure(step, "Sign in to upload files.", { cause: error });
  }
  if (step === "prepare" && isApiError(error, 409, "quota_exceeded")) {
    // The api names the numbers; the reservations of unfinished uploads are part of them.
    return new UploadFailure(step, `${describeApiError(error)} ${PENDING_UPLOADS_NOTE}`, {
      cause: error,
    });
  }
  if (error instanceof ApiError || error instanceof NetworkError) {
    // The api's own message, or the status: never the request path.
    return new UploadFailure(step, describeApiError(error), { cause: error });
  }
  if (error instanceof Error) return new UploadFailure(step, error.message, { cause: error });
  return new UploadFailure(step, String(error));
}

/** Progress and cancellation of one upload, for the page that shows it. */
export interface UploadCallbacks {
  onStep?: (step: UploadStep) => void;
  onProgress?: (progress: UploadProgress) => void;
  signal?: AbortSignal;
  storageOrigin?: string;
}

/**
 * The last step, which records the uploaded file: by default a body-less POST
 * to `completePath(uploadId)`; a `complete` callback replaces it, for example to
 * record a manual result with `evidence_upload_id`.
 */
export type CompleteStep =
  | { completePath: (uploadId: string) => string; complete?: undefined }
  | {
      complete: (uploadId: string, signal: AbortSignal | undefined) => Promise<unknown>;
      completePath?: undefined;
    };

export type SignedUploadOptions = UploadCallbacks &
  CompleteStep & {
    startPath: string;
    /** JSON body of the start request, for example {file_name, size}. */
    startBody: unknown;
    file: File;
    /** Client-side limit, checked before anything is sent. */
    limitBytes: number;
  };

/**
 * Runs the three upload steps and returns the api's answer to the last one.
 * Throws UploadFailure naming the step that failed; aborts are rethrown.
 */
export async function uploadThroughSignedUrl(options: SignedUploadOptions): Promise<unknown> {
  const { file, limitBytes, onStep, onProgress, signal } = options;
  if (file.size === 0) throw new UploadFailure("prepare", "The file is empty.");
  if (file.size > limitBytes) throw new UploadFailure("prepare", tooLarge(file, limitBytes));

  onStep?.("prepare");
  let ticket: UploadTicket;
  try {
    const body = await apiFetch(options.startPath, {
      method: "POST",
      json: options.startBody,
      ...(signal === undefined ? {} : { signal }),
    });
    ticket = parseUploadTicket(body, options.storageOrigin ?? buildStorageOrigin());
  } catch (error) {
    throw apiStepFailure("prepare", error);
  }
  if (file.size > ticket.maxBytes) {
    throw new UploadFailure("prepare", tooLarge(file, ticket.maxBytes));
  }
  if (ticket.expiresAt <= Date.now()) {
    throw new UploadFailure("prepare", "The upload link expired before the file was sent.");
  }

  onStep?.("send");
  onProgress?.({ sent: 0, total: file.size });
  await sendFile(ticket, file, onProgress, signal);

  onStep?.("check");
  try {
    if (options.complete !== undefined) return await options.complete(ticket.uploadId, signal);
    return await apiFetch(options.completePath(ticket.uploadId), {
      method: "POST",
      ...(signal === undefined ? {} : { signal }),
    });
  } catch (error) {
    throw apiStepFailure("check", error);
  }
}

function isContainer(body: unknown): body is ContainerOut {
  return (
    isRecord(body) &&
    typeof body.id === "number" &&
    typeof body.display_name === "string" &&
    typeof body.digest === "string" &&
    typeof body.size === "number"
  );
}

/** Uploads one container (PRD F3) through the signed-URL flow; returns what the api recorded. */
export async function uploadContainer(
  file: File,
  options: UploadCallbacks = {},
): Promise<ContainerOut> {
  const start: UploadStart = { file_name: file.name, size: file.size };
  const body = await uploadThroughSignedUrl({
    ...options,
    startPath: "/api/containers/uploads",
    startBody: start,
    completePath: (uploadId) => `/api/containers/uploads/${encodeURIComponent(uploadId)}/complete`,
    file,
    limitBytes: CONTAINER_UPLOAD_LIMIT,
  });
  if (!isContainer(body)) {
    throw new UploadFailure("check", "The api's answer does not describe a container.");
  }
  return body;
}

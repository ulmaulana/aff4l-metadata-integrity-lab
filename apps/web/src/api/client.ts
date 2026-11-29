/**
 * The only way apps/web talks to the API. Data hooks are written against the
 * generated types in @coverage/api-types; this wrapper adds what every request
 * needs: the session cookie, the CSRF header and typed errors.
 *
 * The web and the api share one origin (ADR 0005): the api serves /api/*. The
 * CSRF token is read from the `coverage_csrf` cookie; a lost cookie is restored
 * by GET /api/me.
 */

export const CSRF_COOKIE = "coverage_csrf";
export const CSRF_HEADER = "X-CSRF-Token";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** Extra facts an API error carries, for example the quota that was reached. */
export type ApiErrorDetails = Record<string, unknown> | Record<string, unknown>[];

/** The `error` object of the API's error body: `{"error": {"code", "message", "details"}}`. */
export interface ApiErrorPayload {
  code: string;
  message: string;
  details: ApiErrorDetails | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Reads the API's error body; returns null for anything else (a proxy page, plain text). */
export function parseErrorBody(body: unknown): ApiErrorPayload | null {
  if (!isRecord(body) || !isRecord(body.error)) return null;
  const { code, message, details } = body.error;
  if (typeof code !== "string" || typeof message !== "string") return null;
  let parsedDetails: ApiErrorDetails | null = null;
  if (isRecord(details)) parsedDetails = details;
  else if (Array.isArray(details) && details.every(isRecord)) parsedDetails = details;
  return { code, message, details: parsedDetails };
}

/**
 * The API answered with a status outside 200-299. `message` is the API's own
 * message when it sent one (it names the step that failed); otherwise it states
 * the method, path and status.
 */
export class ApiError extends Error {
  override readonly name = "ApiError";
  readonly method: string;
  readonly path: string;
  readonly status: number;
  /** Stable error code from the API, for example "quota_exceeded"; null without an API error body. */
  readonly code: string | null;
  /** Extra facts from the API, for example the quota limit; null when absent. */
  readonly details: ApiErrorDetails | null;
  /** Parsed JSON body, or the text body, or null when there was none. */
  readonly body: unknown;
  /** Seconds to wait before trying again, from a Retry-After header in seconds; null without one. */
  readonly retryAfterSeconds: number | null;

  constructor(method: string, path: string, status: number, body: unknown, headers?: Headers) {
    const payload = parseErrorBody(body);
    super(payload?.message ?? `${method} ${path} failed with HTTP ${String(status)}`);
    this.method = method;
    this.path = path;
    this.status = status;
    this.code = payload?.code ?? null;
    this.details = payload?.details ?? null;
    this.body = body;
    this.retryAfterSeconds = parseRetryAfter(headers?.get("Retry-After") ?? null);
  }
}

/** Retry-After in delay-seconds form ("120"); the HTTP-date form is not used by the API. */
export function parseRetryAfter(value: string | null): number | null {
  if (value === null || !/^\d{1,9}$/.test(value.trim())) return null;
  return Number(value.trim());
}

/** The request never reached the API or no response came back. */
export class NetworkError extends Error {
  override readonly name = "NetworkError";
  readonly method: string;
  readonly path: string;

  constructor(method: string, path: string, options: { cause: unknown }) {
    super(`${method} ${path} could not reach the API`, options);
    this.method = method;
    this.path = path;
  }
}

/** A state-changing request was attempted without the CSRF cookie. */
export class MissingCsrfTokenError extends Error {
  override readonly name = "MissingCsrfTokenError";
  readonly method: string;
  readonly path: string;

  constructor(method: string, path: string) {
    super(`${method} ${path} needs the ${CSRF_COOKIE} cookie, which is not set`);
    this.method = method;
    this.path = path;
  }
}

/** Reads one cookie value from a `document.cookie` style string. */
export function readCookie(name: string, cookies: string = document.cookie): string | null {
  for (const part of cookies.split(";")) {
    const separator = part.indexOf("=");
    if (separator === -1) continue;
    if (part.slice(0, separator).trim() === name) {
      const value = part.slice(separator + 1).trim();
      try {
        return decodeURIComponent(value);
      } catch {
        return value;
      }
    }
  }
  return null;
}

export interface ApiRequestOptions {
  method?: string;
  /** Serialized as JSON with a matching Content-Type. */
  json?: unknown;
  /** Sent as is, for example FormData for a container upload. */
  body?: BodyInit;
  headers?: HeadersInit;
  signal?: AbortSignal;
}

/** A 2xx answer whose body is not JSON, for example an HTML page from a misrouted request. */
export class UnexpectedResponseError extends Error {
  override readonly name = "UnexpectedResponseError";
  readonly method: string;
  readonly path: string;
  readonly contentType: string;

  constructor(method: string, path: string, contentType: string) {
    super(`${method} ${path} answered with ${contentType || "no content type"} instead of JSON`);
    this.method = method;
    this.path = path;
    this.contentType = contentType;
  }
}

const JSON_TYPE = /^application\/(.+\+)?json\b/i;

async function readBody(response: Response): Promise<{ parsed: unknown; json: boolean }> {
  if (response.status === 204 || response.status === 205) return { parsed: null, json: true };
  const text = await response.text();
  if (text === "") return { parsed: null, json: true };
  if (JSON_TYPE.test(response.headers.get("Content-Type") ?? "")) {
    try {
      return { parsed: JSON.parse(text) as unknown, json: true };
    } catch {
      return { parsed: text, json: false };
    }
  }
  return { parsed: text, json: false };
}

/** Prefix of every API route (apps/api mounts all routers under /api). */
export const API_PREFIX = "/api/";

/**
 * Resolves `path` against this page's origin the way the browser will, and
 * accepts it only when the result stays on this origin and under /api/.
 * Resolving first defeats tricks such as backslashes or tabs that a browser
 * turns into a different host.
 */
export function resolveApiUrl(path: string): URL {
  const { origin } = window.location;
  const url = new URL(path, origin);
  if (url.origin !== origin || !url.pathname.startsWith(API_PREFIX)) {
    throw new TypeError(`API requests must stay on this origin under ${API_PREFIX}, got ${path}`);
  }
  return url;
}

/**
 * Sends a request to the API and returns the parsed body.
 *
 * - Only same-origin paths under /api/ are accepted (see resolveApiUrl).
 * - Always sends credentials, so the server-side session cookie travels along.
 * - Adds `X-CSRF-Token` from the `coverage_csrf` cookie to every request that is
 *   not GET, HEAD or OPTIONS.
 * - Throws ApiError for non-2xx responses, UnexpectedResponseError for a 2xx
 *   answer that is not JSON, NetworkError when the API cannot be reached and
 *   MissingCsrfTokenError when the CSRF cookie is absent. Aborts are rethrown
 *   unchanged.
 */
export async function apiFetch(path: string, options: ApiRequestOptions = {}): Promise<unknown> {
  const url = resolveApiUrl(path);
  const method = (options.method ?? "GET").toUpperCase();
  const headers = new Headers(options.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");

  if (!SAFE_METHODS.has(method)) {
    const token = readCookie(CSRF_COOKIE);
    if (token === null || token === "") throw new MissingCsrfTokenError(method, path);
    headers.set(CSRF_HEADER, token);
  }

  let body = options.body;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body ?? null,
      credentials: "include",
      signal: options.signal ?? null,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new NetworkError(method, path, { cause: error });
  }

  const { parsed, json } = await readBody(response);
  if (!response.ok) throw new ApiError(method, path, response.status, parsed, response.headers);
  if (!json) {
    throw new UnexpectedResponseError(method, path, response.headers.get("Content-Type") ?? "");
  }
  return parsed;
}

// --- typed requests ---------------------------------------------------------------------------

/** GET a JSON resource; its response model (a generated type) is `T`. */
export async function getJson<T>(
  path: string,
  signal?: AbortSignal,
  headers?: HeadersInit,
): Promise<T> {
  return (await apiFetch(path, { signal, headers })) as T;
}

/** A state-changing request with an optional JSON body; apiFetch adds the CSRF header. */
export async function sendJson<T>(
  method: "POST" | "DELETE",
  path: string,
  json?: unknown,
  signal?: AbortSignal,
  headers?: HeadersInit,
): Promise<T> {
  return (await apiFetch(
    path,
    json === undefined ? { method, signal, headers } : { method, json, signal, headers },
  )) as T;
}

// --- errors as sentences ----------------------------------------------------------------------

/**
 * One sentence about a failed request, safe to show: the API's own message
 * (it names the step that failed), otherwise the status. Request paths and
 * headers are never shown; a share link's token travels in a header
 * (X-Share-Token) and must stay off the page.
 */
export function describeApiError(error: unknown): string {
  if (error instanceof ApiError) {
    return error.code === null ? `The API answered HTTP ${String(error.status)}.` : error.message;
  }
  if (error instanceof NetworkError) return "The API could not be reached.";
  if (error instanceof MissingCsrfTokenError) {
    return "The request check cookie is missing. Reload the page and sign in again.";
  }
  return "The API's answer could not be read.";
}

/** True when the API answered with this status (and, when given, this error code). */
export function isApiError(error: unknown, status: number, code?: string): error is ApiError {
  return (
    error instanceof ApiError &&
    error.status === status &&
    (code === undefined || error.code === code)
  );
}

// --- signed URLs (ADR 0005) -------------------------------------------------------------------

/** The storage origin this build allows ("" when uploads and downloads stay on this origin). */
export function buildStorageOrigin(): string {
  return import.meta.env.VITE_COVERAGE_STORAGE_ORIGIN ?? "";
}

/**
 * Accepts a signed upload or download URL only on this origin under /api/
 * (local storage backend) or on the configured storage origin over https, never
 * with credentials. These are the origins the Content-Security-Policy allows.
 */
export function resolveSignedUrl(raw: string, storageOrigin: string = buildStorageOrigin()): URL {
  const { origin } = window.location;
  const url = new URL(raw, origin);
  const local = url.origin === origin && url.pathname.startsWith(API_PREFIX);
  const storage = storageOrigin !== "" && url.origin === storageOrigin && url.protocol === "https:";
  if ((!local && !storage) || url.username !== "" || url.password !== "") {
    throw new TypeError(
      `The signed URL points to an origin this page does not allow: ${url.origin}`,
    );
  }
  return url;
}

// --- downloads --------------------------------------------------------------------------------

/** A download the API signed: `DownloadOut` of the OpenAPI schema. */
interface SignedDownload {
  url: string;
  file_name: string;
}

function clickLink(href: string, fileName: string): void {
  const link = document.createElement("a");
  link.href = href;
  link.download = fileName;
  link.rel = "noopener";
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

/**
 * Asks the API for a short-lived download URL (a container, a run's evidence)
 * and follows it. The URL is accepted only where resolveSignedUrl allows.
 * `headers` go with the request to the API only, never to the signed URL.
 */
export async function openSignedDownload(path: string, headers?: HeadersInit): Promise<string> {
  const ticket = await getJson<SignedDownload>(path, undefined, headers);
  clickLink(resolveSignedUrl(ticket.url).href, ticket.file_name);
  return ticket.file_name;
}

const ATTACHMENT_NAME = /filename="([^"\\/]+)"/i;

/** The file name of a `Content-Disposition: attachment; filename="..."` header. */
export function attachmentName(header: string | null, fallback: string): string {
  const name = header === null ? undefined : ATTACHMENT_NAME.exec(header)?.[1]?.trim();
  return name === undefined || name === "" ? fallback : name;
}

/** Hands a blob to the browser as a file download. */
export function saveBlob(blob: Blob, fileName: string): void {
  const href = URL.createObjectURL(blob);
  clickLink(href, fileName);
  window.setTimeout(() => {
    URL.revokeObjectURL(href);
  }, 1000);
}

/**
 * Downloads a file the API streams itself (CSV and JSON exports) with the
 * session cookie and saves it under the server's file name. `headers` are
 * added to the request, for example a share link's X-Share-Token. Errors
 * arrive as ApiError, so the page can name the step that failed.
 */
export async function downloadFromApi(
  path: string,
  fallbackName: string,
  headers?: HeadersInit,
): Promise<string> {
  const url = resolveApiUrl(path);
  const requestHeaders = new Headers(headers);
  requestHeaders.set("Accept", "*/*");
  let response: Response;
  try {
    response = await fetch(url, { credentials: "include", headers: requestHeaders });
  } catch (error) {
    throw new NetworkError("GET", path, { cause: error });
  }
  if (!response.ok) {
    const text = await response.text();
    let body: unknown = text === "" ? null : text;
    try {
      body = JSON.parse(text) as unknown;
    } catch {
      // Not JSON: keep the text; describeApiError then reports the status only.
    }
    throw new ApiError("GET", path, response.status, body);
  }
  const fileName = attachmentName(response.headers.get("Content-Disposition"), fallbackName);
  saveBlob(await response.blob(), fileName);
  return fileName;
}

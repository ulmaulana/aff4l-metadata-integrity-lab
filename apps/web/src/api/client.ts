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

  constructor(method: string, path: string, status: number, body: unknown) {
    const payload = parseErrorBody(body);
    super(payload?.message ?? `${method} ${path} failed with HTTP ${String(status)}`);
    this.method = method;
    this.path = path;
    this.status = status;
    this.code = payload?.code ?? null;
    this.details = payload?.details ?? null;
    this.body = body;
  }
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

async function readBody(response: Response): Promise<unknown> {
  if (response.status === 204 || response.status === 205) return null;
  const text = await response.text();
  if (text === "") return null;
  const contentType = response.headers.get("Content-Type") ?? "";
  if (/^application\/(.+\+)?json\b/i.test(contentType)) {
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  }
  return text;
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
 * - Throws ApiError for non-2xx responses, NetworkError when the API cannot be
 *   reached and MissingCsrfTokenError when the CSRF cookie is absent. Aborts are
 *   rethrown unchanged.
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

  const parsed = await readBody(response);
  if (!response.ok) throw new ApiError(method, path, response.status, parsed);
  return parsed;
}

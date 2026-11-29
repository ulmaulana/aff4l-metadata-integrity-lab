import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  CSRF_HEADER,
  MissingCsrfTokenError,
  NetworkError,
  UnexpectedResponseError,
  apiFetch,
  parseErrorBody,
  readCookie,
  resolveApiUrl,
} from "../../src/api/client";

const fetchMock = vi.fn<typeof fetch>();

function lastRequest(): { url: string; init: RequestInit; headers: Headers } {
  const call = fetchMock.mock.calls.at(-1);
  if (call === undefined) throw new Error("fetch was not called");
  const [input, init = {}] = call;
  const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  return { url, init, headers: new Headers(init.headers) };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function clearCookies() {
  for (const part of document.cookie.split(";")) {
    const name = part.split("=")[0]?.trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
}

/** Error bodies in the API's format (apps/api/src/coverage_api/errors.py). Fixtures. */
const quotaError = {
  error: {
    code: "quota_exceeded",
    message: "Run quota reached: 200 of 200 runs started today (UTC); this needs 1 more.",
    details: { kind: "runs", limit: 200, used: 200, requested: 1 },
  },
};

const validationError = {
  error: {
    code: "invalid_request",
    message: "Request check failed: a field is missing or invalid.",
    details: [{ location: ["body", "name"], message: "Field required" }],
  },
};

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
  clearCookies();
});

describe("readCookie", () => {
  it("finds a cookie among others and decodes it", () => {
    expect(readCookie("coverage_csrf", "a=1; coverage_csrf=abc%3D%3D; b=2")).toBe("abc==");
    expect(readCookie("missing", "a=1")).toBeNull();
  });
});

describe("parseErrorBody", () => {
  it("reads code, message and details from the error object", () => {
    expect(parseErrorBody(quotaError)).toEqual(quotaError.error);
    expect(parseErrorBody(validationError)).toEqual(validationError.error);
  });

  it("treats a missing details field as null", () => {
    expect(parseErrorBody({ error: { code: "not_found", message: "Run not found." } })).toEqual({
      code: "not_found",
      message: "Run not found.",
      details: null,
    });
  });

  it("rejects bodies that are not the API error format", () => {
    expect(parseErrorBody({ detail: "Not Found" })).toBeNull();
    expect(parseErrorBody({ error: "boom" })).toBeNull();
    expect(parseErrorBody({ error: { code: 1, message: "x" } })).toBeNull();
    expect(parseErrorBody("Bad gateway")).toBeNull();
    expect(parseErrorBody(null)).toBeNull();
  });
});

describe("resolveApiUrl", () => {
  it("accepts same-origin paths under /api/", () => {
    expect(resolveApiUrl("/api/run-sets?limit=5").href).toBe(
      `${window.location.origin}/api/run-sets?limit=5`,
    );
  });

  it.each([
    ["https://evil.example/api/x"],
    ["//evil.example/api/x"],
    ["/\\evil.example/api/x"],
    ["/\t/evil.example/api/x"],
    ["\\\\evil.example/api/x"],
    ["/other/path"],
    ["/api"],
    ["/api/../account"],
    ["/apix/runs"],
  ])("rejects %j", (path) => {
    expect(() => resolveApiUrl(path)).toThrow(TypeError);
  });
});

describe("apiFetch", () => {
  it("sends credentials and no CSRF header on GET", async () => {
    document.cookie = "coverage_csrf=token-1; path=/";
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await expect(apiFetch("/api/example")).resolves.toEqual({ ok: true });

    const { url, init, headers } = lastRequest();
    expect(url).toBe(`${window.location.origin}/api/example`);
    expect(init.method).toBe("GET");
    expect(init.credentials).toBe("include");
    expect(headers.has(CSRF_HEADER)).toBe(false);
    expect(headers.get("Accept")).toBe("application/json");
  });

  it("sends the CSRF token from the coverage_csrf cookie on state-changing requests", async () => {
    document.cookie = "coverage_csrf=token-2; path=/";
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));

    await expect(apiFetch("/api/example", { method: "post", json: { a: 1 } })).resolves.toBeNull();

    const { init, headers } = lastRequest();
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(headers.get("X-CSRF-Token")).toBe("token-2");
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
  });

  it("refuses a state-changing request without the CSRF cookie", async () => {
    await expect(apiFetch("/api/example", { method: "DELETE" })).rejects.toBeInstanceOf(
      MissingCsrfTokenError,
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("throws ApiError with the API's code, message and details", async () => {
    fetchMock.mockResolvedValue(jsonResponse(quotaError, 409));

    const error = await apiFetch("/api/example").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(409);
    expect(apiError.code).toBe("quota_exceeded");
    expect(apiError.message).toBe(quotaError.error.message);
    expect(apiError.details).toEqual({ kind: "runs", limit: 200, used: 200, requested: 1 });
  });

  it("keeps list details of a validation error", async () => {
    fetchMock.mockResolvedValue(jsonResponse(validationError, 422));

    const error = (await apiFetch("/api/example").catch((caught: unknown) => caught)) as ApiError;

    expect(error.code).toBe("invalid_request");
    expect(error.details).toEqual(validationError.error.details);
  });

  it("falls back to method, path and status when the body is not an API error", async () => {
    fetchMock.mockResolvedValue(new Response("Bad gateway", { status: 502 }));

    const error = (await apiFetch("/api/example").catch((caught: unknown) => caught)) as ApiError;

    expect(error.message).toBe("GET /api/example failed with HTTP 502");
    expect(error.body).toBe("Bad gateway");
    expect(error.code).toBeNull();
    expect(error.details).toBeNull();
  });

  it("names method, path and content type when a 2xx answer is not JSON", async () => {
    fetchMock.mockResolvedValue(
      new Response("<!doctype html>", { status: 200, headers: { "Content-Type": "text/html" } }),
    );

    const error = await apiFetch("/api/example").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(UnexpectedResponseError);
    expect((error as UnexpectedResponseError).message).toBe(
      "GET /api/example answered with text/html instead of JSON",
    );
  });

  it("wraps transport failures in NetworkError", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    const error = await apiFetch("/api/example").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(NetworkError);
    expect((error as NetworkError).cause).toBeInstanceOf(TypeError);
  });

  it("rethrows aborts unchanged", async () => {
    const abort = new DOMException("The operation was aborted.", "AbortError");
    fetchMock.mockRejectedValue(abort);

    await expect(apiFetch("/api/example")).rejects.toBe(abort);
  });

  it.each([
    ["https://example.org/api"],
    ["//example.org/api"],
    ["/\\evil.example/x"],
    ["/\t/evil.example/x"],
    ["/not-api/x"],
  ])("never sends a request for %j", async (path) => {
    await expect(apiFetch(path)).rejects.toBeInstanceOf(TypeError);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

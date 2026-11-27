// Security headers of the web app, in one place. `vite preview` (and with it
// the Playwright suite) sends exactly these; the Vercel configuration owned by
// infra takes its Content-Security-Policy from here too (ADR 0005). Plain
// JavaScript so Node can import it without a build step.

/**
 * Validates the build-time storage origin (VITE_COVERAGE_STORAGE_ORIGIN): the
 * Supabase project origin that signed container uploads go to. Returns the
 * normalized origin, or "" when uploads stay on the web's own origin (local
 * storage in development, tests and the Windows presentation).
 *
 * @param {string | undefined} value
 * @returns {string}
 */
export function normalizeStorageOrigin(value) {
  const trimmed = (value ?? "").trim();
  if (trimmed === "") return "";
  let url;
  try {
    url = new URL(trimmed);
  } catch {
    throw new TypeError(`VITE_COVERAGE_STORAGE_ORIGIN is not a URL: ${trimmed}`);
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    throw new TypeError(`VITE_COVERAGE_STORAGE_ORIGIN must use https: ${trimmed}`);
  }
  if (trimmed.replace(/\/$/, "") !== url.origin) {
    throw new TypeError(
      `VITE_COVERAGE_STORAGE_ORIGIN must be an origin only, without path, query or credentials: ${trimmed}`,
    );
  }
  return url.origin;
}

/**
 * The strict policy: everything from the web's own origin (the api is served
 * there too, under /api), uploads also to the storage origin, no inline script
 * or style, no framing.
 *
 * @param {string} storageOrigin normalized origin, or "" for same-origin only
 * @returns {string}
 */
export function contentSecurityPolicy(storageOrigin) {
  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    storageOrigin === "" ? "connect-src 'self'" : `connect-src 'self' ${storageOrigin}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

/**
 * Headers for every response of the web app.
 *
 * @param {string} storageOrigin normalized origin, or "" for same-origin only
 * @returns {{ key: string; value: string }[]}
 */
export function securityHeaders(storageOrigin) {
  return [
    { key: "Content-Security-Policy", value: contentSecurityPolicy(storageOrigin) },
    { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "same-origin" },
    {
      key: "Permissions-Policy",
      value:
        "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()",
    },
  ];
}

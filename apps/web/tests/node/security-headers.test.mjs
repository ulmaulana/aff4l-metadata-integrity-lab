// @vitest-environment node
// Tests for apps/web/security-headers.mjs, the single source of the web's
// response headers (vite preview and the Vercel configuration).

import { describe, expect, it } from "vitest";
import {
  contentSecurityPolicy,
  normalizeStorageOrigin,
  securityHeaders,
} from "../../security-headers.mjs";

function headerMap(storageOrigin) {
  return Object.fromEntries(securityHeaders(storageOrigin).map(({ key, value }) => [key, value]));
}

describe("normalizeStorageOrigin", () => {
  it("treats unset and empty as same-origin only", () => {
    expect(normalizeStorageOrigin(undefined)).toBe("");
    expect(normalizeStorageOrigin("  ")).toBe("");
  });

  it("accepts a bare origin, with or without a trailing slash", () => {
    expect(normalizeStorageOrigin("https://abcdefgh.supabase.co/")).toBe(
      "https://abcdefgh.supabase.co",
    );
  });

  it.each([
    ["abcdefgh.supabase.co"],
    ["https://abcdefgh.supabase.co/storage/v1"],
    ["https://abcdefgh.supabase.co?x=1"],
    ["https://user:pw@abcdefgh.supabase.co"],
    ["ftp://abcdefgh.supabase.co"],
  ])("rejects %j", (value) => {
    expect(() => normalizeStorageOrigin(value)).toThrow(TypeError);
  });
});

describe("contentSecurityPolicy", () => {
  it("allows connections to this origin only when no storage origin is set", () => {
    const policy = contentSecurityPolicy("");
    expect(policy).toBe(
      "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; " +
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
    );
  });

  it("adds exactly the storage origin to connect-src and nothing else", () => {
    const policy = contentSecurityPolicy("https://abcdefgh.supabase.co");
    expect(policy).toContain("connect-src 'self' https://abcdefgh.supabase.co;");
    expect(policy.match(/supabase/g)).toHaveLength(1);
    expect(policy).toContain("default-src 'self';");
    expect(policy).toContain("script-src 'self';");
  });

  it("never allows inline code, eval or wildcards", () => {
    for (const origin of ["", "https://abcdefgh.supabase.co"]) {
      expect(contentSecurityPolicy(origin)).not.toMatch(/unsafe-inline|unsafe-eval|\*|data:/);
    }
  });
});

describe("securityHeaders", () => {
  it.each([[""], ["https://abcdefgh.supabase.co"]])("sends the full set for %j", (origin) => {
    const headers = headerMap(origin);
    expect(Object.keys(headers)).toEqual([
      "Content-Security-Policy",
      "Strict-Transport-Security",
      "X-Content-Type-Options",
      "Referrer-Policy",
      "Permissions-Policy",
    ]);
    expect(headers["Content-Security-Policy"]).toBe(contentSecurityPolicy(origin));
    expect(headers["Content-Security-Policy"]).toContain("frame-ancestors 'none'");
    expect(headers["Strict-Transport-Security"]).toMatch(/^max-age=\d{8,}; includeSubDomains$/);
    expect(headers["X-Content-Type-Options"]).toBe("nosniff");
    expect(headers["Referrer-Policy"]).toBe("same-origin");
    expect(headers["Permissions-Policy"]).toContain("camera=()");
  });
});

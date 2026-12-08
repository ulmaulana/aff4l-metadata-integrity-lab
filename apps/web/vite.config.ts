import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";
import { blockApiForE2e } from "./e2e-api-guard.mjs";
import { normalizeStorageOrigin, securityHeaders } from "./security-headers.mjs";

export default defineConfig(({ mode }) => {
  // Empty means uploads stay on this origin (local storage backend).
  const storageOrigin = normalizeStorageOrigin(
    loadEnv(mode, ".", "VITE_COVERAGE_").VITE_COVERAGE_STORAGE_ORIGIN,
  );
  const rawApiProxy = loadEnv(mode, ".", "VITE_API_").VITE_API_PROXY_TARGET;
  const apiProxyTarget =
    rawApiProxy !== undefined && rawApiProxy !== "" ? rawApiProxy : "http://127.0.0.1:8000";

  // Set only by playwright.config.ts: the preview then has no api proxy at all
  // (e2e-api-guard.mjs answers any /api call itself), so a test can never reach
  // a real api. Unset everywhere else, so dev, the presentation preview and
  // Docker proxy to VITE_API_PROXY_TARGET as before.
  const blockApi = process.env.COVERAGE_E2E_BLOCK_API === "1";

  return {
    plugins: [react(), tailwindcss(), ...(blockApi ? [blockApiForE2e()] : [])],
    define: {
      // The client sees the validated, normalized origin ("" for same-origin only).
      "import.meta.env.VITE_COVERAGE_STORAGE_ORIGIN": JSON.stringify(storageOrigin),
    },
    server: {
      proxy: {
        "/api": { target: apiProxyTarget },
      },
    },
    preview: {
      ...(blockApi ? {} : { proxy: { "/api": { target: apiProxyTarget } } }),
      // The production headers (security-headers.mjs), so the Playwright suite
      // fails on any inline script, injected <style> element, style=""
      // attribute, external font or request to an origin the policy omits.
      headers: Object.fromEntries(
        securityHeaders(storageOrigin).map(({ key, value }) => [key, value]),
      ),
    },
    build: {
      // Never inline assets as data: URIs; the policy allows only 'self'.
      assetsInlineLimit: 0,
    },
    test: {
      environment: "jsdom",
      include: ["tests/unit/**/*.test.{ts,tsx}", "tests/node/**/*.test.mjs"],
      setupFiles: ["tests/unit/setup.ts"],
      // Lets the design-rule test read style sheets with `?raw` instead of empty stubs.
      css: { include: [/\.css\?raw$/] },
    },
  };
});

import { defineConfig, devices } from "@playwright/test";

/**
 * Port of the preview server, from COVERAGE_E2E_PORT (default 4317, its own
 * port: the Windows presentation and `pnpm dev` use 4173). Each port gets its
 * own build directory and result directory, so several Playwright runs can
 * work side by side.
 */
function e2ePort(): number {
  const raw = process.env.COVERAGE_E2E_PORT ?? "";
  if (raw === "") return 4317;
  const port = Number(raw);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    throw new Error(`COVERAGE_E2E_PORT must be a port number from 1024 to 65535, got ${raw}`);
  }
  return port;
}

const port = String(e2ePort());
const origin = `http://127.0.0.1:${port}`;
const buildDir = `.e2e/${port}`;

export default defineConfig({
  testDir: "./tests/e2e",
  outputDir: `test-results/${port}`,
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  reporter: [["list"]],
  // Fails the run when any /api request reached the preview server.
  globalTeardown: "./tests/e2e/global-teardown.ts",
  use: {
    baseURL: origin,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // Production build served by `vite preview`, which also sends the strict CSP.
    // --bypass-lock: previews on other ports may run at the same time.
    command: `pnpm exec vite build --outDir ${buildDir} && pnpm exec vite preview --outDir ${buildDir} --host 127.0.0.1 --port ${port} --strictPort --bypass-lock`,
    url: origin,
    reuseExistingServer: false,
    // The preview gets no api proxy (vite.config.ts), so the suite cannot reach
    // a real api even when one runs on this machine. COVERAGE_E2E_PORT is read
    // again by the global teardown.
    env: { COVERAGE_E2E_BLOCK_API: "1", COVERAGE_E2E_PORT: port },
    timeout: 180_000,
  },
});

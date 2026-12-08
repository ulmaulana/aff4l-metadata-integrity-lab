/**
 * Runs once after the suite, while the preview server is still up. Fails the run
 * when any /api request reached the preview server: every test must answer its
 * /api calls in the browser (mockApi in helpers.ts), so a request that got here
 * is one a test did not mock and, on a normal preview, would have gone to a real api.
 */
import { UNMOCKED_API_REPORT_PATH } from "../../e2e-api-guard.mjs";

export default async function globalTeardown(): Promise<void> {
  const port = process.env.COVERAGE_E2E_PORT ?? "";
  const origin = `http://127.0.0.1:${port === "" ? "4317" : port}`;
  const response = await fetch(`${origin}${UNMOCKED_API_REPORT_PATH}`);
  const report = (await response.json()) as { count: number; requests: string[] };
  if (report.count > 0) {
    throw new Error(
      `${String(report.count)} /api request(s) reached the e2e preview server, so a test did not mock them:\n` +
        report.requests.join("\n"),
    );
  }
}

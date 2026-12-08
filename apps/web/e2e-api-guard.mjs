// End-to-end guard: the Playwright suite serves the build with `vite preview`
// and answers every /api call in the browser (tests/e2e/helpers.ts). This
// plugin makes the preview server itself unable to reach any api: it has no
// proxy, and a /api request that still arrives is answered here with a 404 in
// the api's error format, marked with a header and counted. The count is read
// after the run (tests/e2e/global-teardown.ts), so a call that a test forgot
// to mock fails the run instead of leaving the browser.

/** Path of the counter, read by the global teardown and by the guard test. */
export const UNMOCKED_API_REPORT_PATH = "/__e2e/unmocked-api";

/** Header that marks an answer from this guard. */
export const UNMOCKED_API_HEADER = "x-e2e-unmocked-api";

/**
 * Download fixtures. A download that an <a download> click starts goes through the
 * browser's own network stack, which page.route does not see, so the guard
 * answers the signed-URL paths that start with this prefix (the tests use
 * e2e-download-token) with a small file (the link's download name applies). These are not counted.
 */
export const DOWNLOAD_FIXTURE_PREFIX = "/api/storage/local/e2e-download-";

/** Request header that asks for an answer without being counted (the guard test). */
export const PROBE_HEADER = "x-e2e-probe";

/**
 * @returns {import("vite").Plugin}
 */
export function blockApiForE2e() {
  /** @type {string[]} */
  const unmocked = [];

  /** @type {import("vite").Connect.NextHandleFunction} */
  const guard = (request, response, next) => {
    const url = request.url ?? "";
    const path = url.split("?")[0] ?? "";
    if (path === UNMOCKED_API_REPORT_PATH) {
      response.setHeader("content-type", "application/json");
      response.end(JSON.stringify({ count: unmocked.length, requests: unmocked }));
      return;
    }
    if (path !== "/api" && !path.startsWith("/api/")) {
      next();
      return;
    }
    if (request.method === "GET" && path.startsWith(DOWNLOAD_FIXTURE_PREFIX)) {
      response.setHeader("content-type", "application/zip");
      response.end("fixture download, not a container");
      return;
    }
    if (request.headers[PROBE_HEADER] === undefined) {
      unmocked.push(`${request.method ?? "GET"} ${url}`);
    }
    response.statusCode = 404;
    response.setHeader("content-type", "application/json");
    response.setHeader(UNMOCKED_API_HEADER, "1");
    response.end(
      JSON.stringify({
        error: {
          code: "not_found",
          message: "Not found. The e2e preview has no api; mock this call in the test.",
        },
      }),
    );
  };

  return {
    name: "coverage-e2e-block-api",
    configurePreviewServer(server) {
      server.middlewares.use(guard);
    },
  };
}

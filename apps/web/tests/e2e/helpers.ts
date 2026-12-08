/**
 * Shared Playwright helpers. The api does not run under `vite preview`, so every page
 * test answers its /api calls with page.route (mockApi); an unanswered call is a 404 in
 * the api's error format instead of a proxy error.
 */
import { expect, type Locator, type Page } from "@playwright/test";
import { UNMOCKED_API_HEADER } from "../../e2e-api-guard.mjs";

/**
 * GET /api/me for a signed-in user (a fixture account, not a real one). The sidebar asks
 * for the session on every page, so every test that watches the console answers it.
 */
export const SIGNED_IN_ME = {
  json: {
    signed_in: true,
    user: {
      id: 1,
      username: "fixture",
      display_name: "Fixture Researcher",
      is_admin: false,
      suspended: false,
      created_at: "2026-11-01T08:00:00Z",
    },
  },
};

/** One mocked answer; `headers` (lowercase names) must all be on the request, as the api requires. */
export interface MockAnswer {
  status?: number;
  json: unknown;
  headers?: Readonly<Record<string, string>>;
}

/**
 * Answers /api requests by "METHOD /path?query"; anything else is a 404 in the API's format.
 * A request without the headers its answer requires gets the api's 422 instead.
 */
export async function mockApi(page: Page, routes: Record<string, MockAnswer>) {
  const seen: string[] = [];
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const key = `${request.method()} ${url.pathname}${url.search}`;
      seen.push(key);
      const answer = routes[key];
      if (answer === undefined) {
        await route.fulfill({
          status: 404,
          json: { error: { code: "not_found", message: "Not found." } },
        });
        return;
      }
      const sent = await request.allHeaders();
      const missing = Object.entries(answer.headers ?? {}).filter(
        ([name, value]) => sent[name] !== value,
      );
      await (missing.length > 0
        ? route.fulfill({
            status: 422,
            json: {
              error: {
                code: "invalid_request",
                message: `Request check failed: header ${missing.map(([name]) => name).join(", ")} is missing or wrong.`,
              },
            },
          })
        : route.fulfill({ status: answer.status ?? 200, json: answer.json }));
    },
  );
  return seen;
}

/**
 * Collects console errors (CSP violations among them), page errors, requests to other
 * origins and /api answers that came from the preview server instead of a mock.
 */
export function watchProblems(page: Page, baseURL: string | undefined): string[] {
  const origin = new URL(baseURL ?? "http://127.0.0.1").origin;
  const problems: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(`console: ${message.text()}`);
  });
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== origin) problems.push(`external: ${request.url()}`);
  });
  page.on("response", (response) => {
    if (response.headers()[UNMOCKED_API_HEADER] !== undefined) {
      problems.push(`unmocked api call: ${response.request().method()} ${response.url()}`);
    }
  });
  return problems;
}

/**
 * Guards against a form squeezed to min-content (a width token that resolves to a
 * spacing value, for example): the input keeps at least `min` CSS pixels.
 */
export async function expectUsableWidth(input: Locator, min = 240) {
  expect((await input.boundingBox())?.width ?? 0).toBeGreaterThanOrEqual(min);
}

export async function expectFitsAt360(page: Page) {
  await page.setViewportSize({ width: 360, height: 800 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBe(0);
}

/** Below 1024px: opens the navigation drawer from the menu bar's Menu button. */
export async function openMenu(page: Page) {
  const menu = page.getByRole("button", { name: "Menu" });
  await menu.click();
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

export async function signIn(page: Page, baseURL: string | undefined) {
  await page
    .context()
    .addCookies([
      { name: "coverage_csrf", value: "e2e-csrf-token", url: new URL(baseURL ?? "").origin },
    ]);
}

export async function chooseFile(page: Page, label: string, name: string, size: number) {
  await page.getByLabel(label).evaluate(
    (element, file) => {
      const input = element as HTMLInputElement;
      const transfer = new DataTransfer();
      transfer.items.add(new File([new Uint8Array(file.size)], file.name));
      input.files = transfer.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    },
    { name, size },
  );
}

import { expect, test, type Page } from "@playwright/test";
import { securityHeaders } from "../../security-headers.mjs";

const PRODUCT = "AFF4-L Coverage Lab";

interface PageShell {
  path: string;
  heading: string;
  /** Name of the app bar link that leads to the page, when there is one. */
  link?: string;
}

const pageShells: PageShell[] = [
  { path: "/", heading: "Demonstration run set", link: PRODUCT },
  { path: "/containers", heading: "Containers", link: "Containers" },
  { path: "/containers/c-1", heading: "Container inspector" },
  { path: "/mutations", heading: "Mutations", link: "Mutations" },
  { path: "/runs", heading: "Runs", link: "Runs" },
  { path: "/coverage", heading: "Coverage", link: "Coverage" },
  { path: "/coverage/rs-1", heading: "Coverage matrix" },
  { path: "/diff", heading: "Metadata diff", link: "Diff" },
  { path: "/method", heading: "Method", link: "Method" },
  { path: "/account", heading: "Account" },
  { path: "/admin", heading: "Admin" },
  { path: "/share#AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_", heading: "Shared run set" },
  { path: "/sign-in", heading: "Sign in", link: "Sign in" },
];

/** Collects console errors (CSP violations among them), page errors and requests to other origins. */
function watchProblems(page: Page, baseURL: string | undefined): string[] {
  const origin = new URL(baseURL ?? "http://127.0.0.1").origin;
  const problems: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(`console: ${message.text()}`);
  });
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== origin)
      problems.push(`external request: ${request.url()}`);
  });
  return problems;
}

async function expectNoHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBe(0);
}

for (const shell of pageShells) {
  test(`${shell.path} page shell`, async ({ page, baseURL }) => {
    const problems = watchProblems(page, baseURL);

    if (shell.link === undefined) {
      await page.goto(shell.path);
    } else {
      // Arrive through the app bar, starting from another page.
      await page.goto(shell.path === "/method" ? "/runs" : "/method");
      await page.getByRole("banner").getByRole("link", { name: shell.link, exact: true }).click();
      await expect(page).toHaveURL(
        new RegExp(`${shell.path === "/" ? "/" : shell.path}\\?hash=sha256$`),
      );
    }

    const heading = page.getByRole("heading", { level: 1, name: shell.heading, exact: true });
    await expect(heading).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expect(page).toHaveTitle(`${shell.heading} · ${PRODUCT}`);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
    await expect(page.getByRole("radiogroup", { name: "Hash algorithm" })).toBeVisible();

    // Self-hosted fonts load from this origin under the strict CSP.
    const fonts = await page.evaluate(async () => {
      await document.fonts.ready;
      return [...document.fonts].map((face) => `${face.family}:${face.status}`);
    });
    expect(fonts).toContain("Anybody:loaded");
    expect(fonts.some((face) => face.endsWith(":error"))).toBe(false);

    await expectNoHorizontalScroll(page);
    await page.setViewportSize({ width: 360, height: 800 });
    await expect(heading).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveCount(5);
    await expectNoHorizontalScroll(page);

    expect(problems).toEqual([]);
  });
}

test("the app bar works from the keyboard", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();

  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: PRODUCT })).toBeFocused();

  const main = page.getByRole("navigation", { name: "Main" });
  for (const name of ["Containers", "Mutations", "Runs", "Coverage", "Diff"]) {
    await page.keyboard.press("Tab");
    const link = main.getByRole("link", { name, exact: true });
    await expect(link).toBeFocused();
    const outline = await link.evaluate((element) => {
      const style = getComputedStyle(element);
      return `${style.outlineStyle} ${style.outlineWidth}`;
    });
    expect(outline).toBe("solid 2px");
  }

  await page.keyboard.press("Tab");
  const sha256 = page.getByRole("radio", { name: "SHA-256" });
  await expect(sha256).toBeFocused();
  await page.keyboard.press("ArrowRight");
  const sha512 = page.getByRole("radio", { name: "SHA-512" });
  await expect(sha512).toBeFocused();
  await expect(sha512).toBeChecked();
  await expect(page).toHaveURL(/\?hash=sha512$/);

  await page.keyboard.press("Tab");
  const bar = page.getByRole("banner");
  await expect(bar.getByRole("link", { name: "Method", exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  const signIn = bar.getByRole("link", { name: "Sign in", exact: true });
  await expect(signIn).toBeFocused();

  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/sign-in\?hash=sha512$/);
  await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("main")).toBeFocused();
  await expect(page.getByRole("radio", { name: "SHA-512" })).toBeChecked();
});

test("the skip link moves focus to the content", async ({ page }) => {
  await page.goto("/runs");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
});

test("type uses the width axis of the self-hosted fonts", async ({ page }) => {
  await page.goto("/method");
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toBeVisible();
  const style = await heading.evaluate((element) => {
    const computed = getComputedStyle(element);
    return {
      family: computed.fontFamily,
      stretch: computed.fontStretch,
      variation: computed.fontVariationSettings,
      transform: computed.transform,
    };
  });
  expect(style).toEqual({
    family: "Anybody, sans-serif",
    stretch: "125%",
    variation: '"wdth" 125',
    transform: "none",
  });
  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].map((face) => `${face.family}:${face.status}`);
  });
  expect(fonts).toContain("Martian Mono:loaded");
});

test("state changes take 120 ms and are instant with reduced motion", async ({ browser }) => {
  const normal = await browser.newPage();
  await normal.goto("/");
  const link = normal.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Runs" });
  expect(await link.evaluate((element) => getComputedStyle(element).transitionDuration)).toBe(
    "0.12s",
  );
  await normal.close();

  const reduced = await browser.newPage({ reducedMotion: "reduce" });
  await reduced.goto("/");
  const reducedLink = reduced
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Runs" });
  expect(
    await reducedLink.evaluate((element) => getComputedStyle(element).transitionDuration),
  ).toBe("0s");
  await reduced.close();
});

test("a share link keeps its token in the fragment and off the page", async ({ page }) => {
  const token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_";
  const requested: string[] = [];
  page.on("request", (request) => requested.push(request.url()));
  await page.goto(`/share#${token}`);
  await expect(page.getByRole("heading", { level: 1, name: "Shared run set" })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/share\\?hash=sha256#${token}$`));
  await expect(page.getByText("No shared results to show.")).toBeVisible();
  expect(await page.locator("body").innerText()).not.toContain(token);
  // Browsers never send the fragment: no request URL carries the token.
  expect(requested.filter((url) => url.includes(token))).toEqual([]);
});

test("every response carries the headers from security-headers.mjs", async ({ request }) => {
  // The preview build runs without VITE_COVERAGE_STORAGE_ORIGIN: same-origin only.
  const expected = securityHeaders("");
  expect(expected.length).toBeGreaterThan(0);
  for (const path of ["/", "/runs", "/share"]) {
    const response = await request.get(path);
    expect(response.status()).toBe(200);
    for (const { key, value } of expected) {
      expect(response.headers()[key.toLowerCase()], `${key} on ${path}`).toBe(value);
    }
  }
});
test("the checked segment stays visible in forced colors", async ({ browser }) => {
  const page = await browser.newPage({ forcedColors: "active" });
  await page.goto("/");
  const group = page.getByRole("radiogroup", { name: "Hash algorithm" });
  const styleOf = (name: string) =>
    group.getByText(name, { exact: true }).evaluate((label) => {
      const style = getComputedStyle(label);
      return {
        background: style.backgroundColor,
        color: style.color,
        border: style.borderTopStyle,
      };
    });
  const checked = await styleOf("SHA-256");
  const unchecked = await styleOf("SHA-512");
  expect(checked.background).not.toBe(unchecked.background);
  expect(checked.color).not.toBe(unchecked.color);
  expect(unchecked.border).toBe("solid");
  await page.close();
});

test("a container upload goes through the signed URL with visible progress", async ({
  page,
  context,
  baseURL,
}) => {
  const origin = new URL(baseURL ?? "http://127.0.0.1").origin;
  await context.addCookies([{ name: "coverage_csrf", value: "e2e-csrf-token", url: origin }]);
  const seen: string[] = [];
  // The api is not running under `vite preview`; these routes stand in for it.
  await page.route("**/api/containers/uploads", async (route) => {
    seen.push(
      `${route.request().method()} start csrf=${route.request().headers()["x-csrf-token"] ?? ""}`,
    );
    await route.fulfill({
      json: {
        upload_id: "u-e2e",
        upload_url: "/api/test-storage/u-e2e",
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        max_bytes: 25 * 1024 * 1024,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      },
    });
  });
  await page.route("**/api/test-storage/u-e2e", async (route) => {
    seen.push(`${route.request().method()} storage ${String(route.request().postData()?.length)}`);
    await route.fulfill({ status: 200, body: "" });
  });
  await page.route("**/api/containers/uploads/u-e2e/complete", async (route) => {
    seen.push(`${route.request().method()} complete`);
    // Fixture answer; not a real container.
    await route.fulfill({
      status: 201,
      json: { id: 41, display_name: "upload-test.aff4", digest: "ab".repeat(32), size: 2048 },
    });
  });

  await page.goto("/containers");
  await page.getByLabel("Container file").evaluate((element) => {
    const input = element as HTMLInputElement;
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array(2048)], "upload-test.aff4"));
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await page.getByRole("button", { name: "Add container" }).click();

  const added = page.getByRole("link", { name: "upload-test.aff4" });
  await expect(added).toBeVisible();
  await expect(added).toHaveAttribute("href", "/containers/41");
  expect(seen).toEqual(["POST start csrf=e2e-csrf-token", "PUT storage 2048", "POST complete"]);
});

test("a rejected container shows the step and the api's reason", async ({
  page,
  context,
  baseURL,
}) => {
  const origin = new URL(baseURL ?? "http://127.0.0.1").origin;
  await context.addCookies([{ name: "coverage_csrf", value: "e2e-csrf-token", url: origin }]);
  await page.route("**/api/containers/uploads", (route) =>
    route.fulfill({
      json: {
        upload_id: "u-bad",
        upload_url: "/api/test-storage/u-bad",
        method: "PUT",
        headers: {},
        max_bytes: 25 * 1024 * 1024,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      },
    }),
  );
  await page.route("**/api/test-storage/u-bad", (route) =>
    route.fulfill({ status: 200, body: "" }),
  );
  await page.route("**/api/containers/uploads/u-bad/complete", (route) =>
    route.fulfill({
      status: 422,
      json: {
        error: {
          code: "container_rejected",
          message: "Reading the container failed: the file is not a ZIP archive.",
          details: { reason: "not_zip" },
        },
      },
    }),
  );

  await page.goto("/containers");
  await page.getByLabel("Container file").evaluate((element) => {
    const input = element as HTMLInputElement;
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array(64)], "not-a-container.aff4"));
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await page.getByRole("button", { name: "Add container" }).click();

  const alert = page.getByRole("alert");
  await expect(alert).toContainText("Checking the container failed.");
  await expect(alert).toContainText("Reading the container failed: the file is not a ZIP archive.");
  await expect(page.getByRole("button", { name: "Re-run upload" })).toBeVisible();
});

import { expect, test } from "@playwright/test";
import { PROBE_HEADER, UNMOCKED_API_HEADER } from "../../e2e-api-guard.mjs";
import { securityHeaders } from "../../security-headers.mjs";
import { mockApi } from "./helpers";

const PRODUCT = "AFF4-L Coverage Lab";

// Page shells: containers, the inspector and the diff page are checked in
// containers.spec.ts; mutations and runs in mutations-runs.spec.ts; the home,
// coverage, share, method, sign-in, account and admin pages in
// run-sets-account-admin.spec.ts. Each answers its pages' api calls there.

const VISITOR = { "GET /api/me": { json: { signed_in: false, user: null } } };

test("the sidebar works from the keyboard", async ({ page }) => {
  // The sidebar asks the session who is looking; a visitor gets Sign in.
  await mockApi(page, VISITOR);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();

  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: PRODUCT })).toBeFocused();

  // The Menu button exists only below 1024px, so the next stop is the first workflow page.
  const main = page.getByRole("navigation", { name: "Main" });
  for (const [index, name] of ["Containers", "Mutations", "Runs", "Coverage", "Diff"].entries()) {
    await page.keyboard.press("Tab");
    const link = main.getByRole("link", { name, exact: true });
    await expect(link).toBeFocused();
    await expect(link).toHaveText(`${String(index + 1)}${name}`);
    const outline = await link.evaluate((element) => {
      const style = getComputedStyle(element);
      return `${style.outlineStyle} ${style.outlineWidth}`;
    });
    expect(outline).toBe("solid 2px");
    expect((await link.boundingBox())?.height).toBeGreaterThanOrEqual(44);
  }

  await page.keyboard.press("Tab");
  const bar = page.getByRole("banner");
  await expect(bar.getByRole("link", { name: "Method", exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  const signIn = bar.getByRole("link", { name: "Sign in", exact: true });
  await expect(signIn).toBeFocused();

  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/sign-in\?hash=sha256$/);
  await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("main")).toBeFocused();
});

test("the sidebar is 248px wide on the left, and the content starts after it", async ({ page }) => {
  await mockApi(page, VISITOR);
  await page.goto("/method");
  const sidebar = page.getByRole("banner");
  const box = await sidebar.boundingBox();
  expect(box).toMatchObject({ x: 0, y: 0, width: 248 });
  const content = await page.getByRole("main").boundingBox();
  expect(content?.x).toBeGreaterThanOrEqual(248);
  await expect(page.getByRole("button", { name: "Menu" })).toBeHidden();
  await expect(sidebar.getByRole("radiogroup")).toHaveCount(0);
  // It stays in place while the content scrolls.
  await page.mouse.wheel(0, 2000);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  expect((await sidebar.boundingBox())?.y).toBe(0);
});

test("the hash algorithm is chosen in the page header and follows the reader", async ({ page }) => {
  await mockApi(page, VISITOR);
  await page.goto("/mutations");
  const group = page.getByRole("main").getByRole("radiogroup", { name: "Hash algorithm" });
  await expect(group).toBeVisible();
  await expect(page.getByRole("main").getByText("Hash algorithm", { exact: true })).toBeVisible();
  const sha256 = group.getByRole("radio", { name: "SHA-256" });
  await sha256.focus();
  await page.keyboard.press("ArrowRight");
  const sha512 = group.getByRole("radio", { name: "SHA-512" });
  await expect(sha512).toBeFocused();
  await expect(sha512).toBeChecked();
  await expect(page).toHaveURL(/\/mutations\?hash=sha512$/);

  await page.getByRole("banner").getByRole("link", { name: "Diff", exact: true }).click();
  await expect(page).toHaveURL(/\/diff\?hash=sha512$/);
  await expect(page.getByRole("heading", { level: 1, name: "Metadata diff" })).toBeVisible();
});

test("below 1024px a menu bar opens the navigation as a drawer that pushes the content down", async ({
  page,
}) => {
  await mockApi(page, VISITOR);
  await page.setViewportSize({ width: 800, height: 900 });
  await page.goto("/method");
  const bar = page.getByRole("banner");
  const width = await page.evaluate(() => document.documentElement.clientWidth);
  expect((await bar.boundingBox())?.width).toBe(width);
  const menu = bar.getByRole("button", { name: "Menu" });
  await expect(menu).toBeVisible();
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
  const heading = page.getByRole("heading", { level: 1, name: "Method" });
  const closedTop = (await heading.boundingBox())?.y ?? 0;

  await menu.click();
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link")).toHaveText([
    "1Containers",
    "2Mutations",
    "3Runs",
    "4Coverage",
    "5Diff",
  ]);
  await expect(
    page.getByRole("navigation", { name: "Account and method" }).getByRole("link"),
  ).toHaveText(["Method", "Sign in", "Create account"]);
  // Pushed down, not covered.
  await expect.poll(async () => (await heading.boundingBox())?.y ?? 0).toBeGreaterThan(closedTop);

  await page.keyboard.press("Escape");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();
  await expect(nav).toBeHidden();

  await menu.click();
  await nav.getByRole("link", { name: "Runs" }).click();
  await expect(page).toHaveURL(/\/runs\?hash=sha256$/);
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("main")).toBeFocused();
});

for (const [path, title] of [
  ["/containers", "Sign in to see your containers."],
  ["/mutations", "Sign in to run mutations."],
  ["/runs", "Sign in to see your runs."],
  ["/diff", "Sign in to compare metadata."],
] as const) {
  test(`${path} tells a visitor what it is for and offers Sign in and the demonstration`, async ({
    page,
  }) => {
    const seen = await mockApi(page, VISITOR);
    await page.goto(path);
    const state = page.getByRole("region", { name: title });
    await expect(state).toBeVisible();
    await expect(state.getByText(/^Once signed in, /)).toBeVisible();
    await expect(state.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      `/sign-in?next=${encodeURIComponent(path)}`,
    );
    await state.getByRole("link", { name: "Open the demonstration" }).click();
    await expect(page).toHaveURL(/\/\?hash=sha256$/);
    expect(
      seen.filter((call) => call !== "GET /api/me" && !call.startsWith("GET /api/demo")),
    ).toEqual([]);
  });
}

test("the skip link moves focus to the content", async ({ page }) => {
  await mockApi(page, VISITOR);
  await page.goto("/runs");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
});

test("type uses the width axis of the self-hosted fonts", async ({ page }) => {
  await mockApi(page, VISITOR);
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
  await mockApi(normal, VISITOR);
  await normal.goto("/");
  const link = normal.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Runs" });
  expect(await link.evaluate((element) => getComputedStyle(element).transitionDuration)).toBe(
    "0.12s",
  );
  await normal.close();

  const reduced = await browser.newPage({ reducedMotion: "reduce" });
  await mockApi(reduced, VISITOR);
  await reduced.goto("/");
  const reducedLink = reduced
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Runs" });
  expect(
    await reducedLink.evaluate((element) => getComputedStyle(element).transitionDuration),
  ).toBe("0s");
  await reduced.close();
});

// The share token's path (the fragment, then only the X-Share-Token header
// of /api/shared requests) is checked in run-sets-account-admin.spec.ts.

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

test("the e2e preview has no api: an unmocked /api call is answered by the guard, not proxied", async ({
  request,
}) => {
  // The probe header keeps this deliberate call out of the count that the
  // global teardown turns into a failure.
  const response = await request.get("/api/me", { headers: { [PROBE_HEADER]: "1" } });
  expect(response.status()).toBe(404);
  expect(response.headers()[UNMOCKED_API_HEADER]).toBe("1");
  expect(await response.json()).toMatchObject({ error: { code: "not_found" } });
});

test("the checked segment stays visible in forced colors", async ({ browser }) => {
  const page = await browser.newPage({ forcedColors: "active" });
  await mockApi(page, VISITOR);
  await page.goto("/mutations");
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

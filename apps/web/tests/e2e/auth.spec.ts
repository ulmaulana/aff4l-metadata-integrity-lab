/**
 * Local accounts (PRD F1, ADR 0007) through the one auth panel: create an
 * account and land signed in, sign out and sign in again, a wrong password,
 * a password change, and the layout of the panel. The api does not run under
 * `vite preview`: a small fake answers /api in the API's shapes and keeps the
 * session and the password in this test only. The fixture account and
 * passwords are test values.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import { watchProblems } from "./helpers";

const CSRF = "e2e-csrf-token";
const PASSWORD = "correct horse battery";
const NEW_PASSWORD = "a brand new passphrase";
const MIB = 1024 * 1024;

const user = {
  id: 7,
  username: "ada",
  display_name: "Ada Researcher",
  is_admin: false,
  suspended: false,
  created_at: "2026-11-29T08:00:00Z",
};

interface Sent {
  key: string;
  body: unknown;
  csrf: string | undefined;
  url: string;
}

interface LabStart {
  signedIn: boolean;
  /** The account is suspended; the api still signs it in (`user.suspended`). */
  suspended?: boolean;
  /** Seconds of Retry-After: every sign-in gets 429 too_many_attempts. */
  signInPausedFor?: number;
}

/**
 * A fake api with one account. GET /api/me sets the CSRF cookie when it is
 * missing; sign-out clears it, as the api does. Register, sign-in and the
 * password change are refused (403 csrf_failed) without the matching header.
 */
async function fakeLab(page: Page, baseURL: string | undefined, start: LabStart) {
  const origin = new URL(baseURL ?? "").origin;
  const context = page.context();
  const lab = { signedIn: start.signedIn, password: PASSWORD, sent: [] as Sent[] };
  const account = { ...user, suspended: start.suspended ?? false };
  const me = () =>
    lab.signedIn ? { signed_in: true, user: account } : { signed_in: false, user: null };
  const hasCookie = async () =>
    (await context.cookies(origin)).some((cookie) => cookie.name === "coverage_csrf");

  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const key = `${request.method()} ${url.pathname}${url.search}`;
      const body: unknown = request.method() === "POST" ? request.postDataJSON() : null;
      const csrf = request.headers()["x-csrf-token"];
      lab.sent.push({ key, body, csrf, url: request.url() });
      const answer = (json: unknown, status = 200) => route.fulfill({ status, json });
      const refuse = (status: number, code: string, message: string) =>
        answer({ error: { code, message, details: null } }, status);
      const fields = (body ?? {}) as Record<string, string>;

      if (request.method() === "POST" && csrf !== CSRF) {
        await refuse(403, "csrf_failed", "The request check failed.");
        return;
      }
      switch (key) {
        case "GET /api/me":
          if (!(await hasCookie()))
            await context.addCookies([{ name: "coverage_csrf", value: CSRF, url: origin }]);
          await answer(me());
          return;
        case "POST /api/auth/register":
          lab.password = fields.password ?? "";
          lab.signedIn = true;
          await answer(me(), 201);
          return;
        case "POST /api/auth/login":
          if (start.signInPausedFor !== undefined) {
            await route.fulfill({
              status: 429,
              headers: { "Retry-After": String(start.signInPausedFor) },
              json: {
                error: {
                  code: "too_many_attempts",
                  message: "Sign-in paused: too many attempts. Try again in 2 minutes.",
                  details: null,
                },
              },
            });
            return;
          }
          if (fields.username !== user.username || fields.password !== lab.password) {
            await refuse(401, "invalid_credentials", "Sign-in failed.");
            return;
          }
          lab.signedIn = true;
          await answer(me());
          return;
        case "POST /api/auth/logout":
          lab.signedIn = false;
          await context.clearCookies({ name: "coverage_csrf" });
          await answer({ signed_out: true, sessions_ended: 1 });
          return;
        case "POST /api/account/password":
          if (fields.current_password !== lab.password) {
            await refuse(422, "current_password_invalid", "The current password is wrong.");
            return;
          }
          lab.password = fields.new_password ?? "";
          await answer({ changed: true, other_sessions_ended: 2 });
          return;
        case "GET /api/account":
          await answer({
            user: account,
            usage: {
              storage_bytes: 0,
              storage_reserved_bytes: 0,
              storage_bytes_limit: 200 * MIB,
              runs_today: 0,
              runs_per_day_limit: 200,
              queued_jobs: 0,
              queued_jobs_limit: 20,
              pending_runs: 0,
            },
          });
          return;
        case "GET /api/containers?limit=25&offset=0":
          await answer({ items: [], total: 0, limit: 25, offset: 0 });
          return;
        // The method page, where a test starts, lists the verifiers; none are needed here.
        case "GET /api/verifiers":
          await answer({ verifiers: [] });
          return;
        default:
          await refuse(404, "not_found", "Not found.");
      }
    },
  );
  return lab;
}

const panel = (page: Page) => page.getByRole("region", { name: "Sign in or create an account" });
const segment = (page: Page, name: string) =>
  page
    .getByRole("radiogroup", { name: "Sign in or create an account" })
    .getByText(name, { exact: true });

/** Nothing about a password may reach an address the browser saw. */
function expectNoPasswordInUrls(sent: readonly Sent[], page: Page) {
  for (const secret of [PASSWORD, NEW_PASSWORD]) {
    expect(sent.some((item) => item.url.includes(encodeURIComponent(secret)))).toBe(false);
    expect(page.url()).not.toContain(encodeURIComponent(secret));
  }
}

test("create account: the rules are explained, then the account lands signed in", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  const lab = await fakeLab(page, baseURL, { signedIn: false });
  await page.goto("/method");
  await page.getByRole("banner").getByRole("link", { name: "Create account", exact: true }).click();
  await expect(page).toHaveURL(/\/register\?hash=sha256$/);
  await expect(page.getByRole("heading", { level: 1, name: "Create account" })).toBeVisible();
  const form = panel(page).getByRole("form", { name: "Create account" });
  await expect(form.getByText(/3–32 characters: a–z, 0–9, _ and -/)).toBeVisible();

  await form.getByLabel("Username").fill("ada");
  await form.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await form.getByLabel("Confirm password").fill("not the same password");
  await form.getByRole("button", { name: "Create account" }).click();
  await expect(form.getByText("The two passwords do not match.")).toBeVisible();
  expect(lab.sent.filter((item) => item.key.startsWith("POST"))).toEqual([]);

  await form.getByLabel("Confirm password").fill(PASSWORD);
  await form.getByLabel("Display name (optional)").fill("Ada Researcher");
  await form.getByRole("button", { name: "Create account" }).click();

  await expect(page).toHaveURL(/\/containers\?hash=sha256$/);
  await expect(page.getByRole("heading", { level: 1, name: "Containers" })).toBeVisible();
  const account = page.getByRole("navigation", { name: "Account and method" });
  await expect(account.getByRole("link")).toHaveText(["Method", "Account"]);
  const register = lab.sent.find((item) => item.key === "POST /api/auth/register");
  expect(register?.body).toEqual({
    username: "ada",
    password: PASSWORD,
    display_name: "Ada Researcher",
  });
  expect(register?.csrf).toBe(CSRF);
  expectNoPasswordInUrls(lab.sent, page);
  expect(problems).toEqual([]);
});

test("sign out, then sign in again after the CSRF cookie is set anew", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  const lab = await fakeLab(page, baseURL, { signedIn: true });
  await page.goto("/account");
  await expect(page.getByText("Ada Researcher")).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByText("Sign in to see your account.")).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === "coverage_csrf")).toBe(
    false,
  );

  await page.getByRole("banner").getByRole("link", { name: "Sign in", exact: true }).click();
  const form = panel(page).getByRole("form", { name: "Sign in" });
  await form.getByLabel("Username").fill("ada");
  await form.getByLabel("Password").fill(PASSWORD);
  const before = lab.sent.length;
  await form.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/containers\?hash=sha256$/);
  // The sign-in asked GET /api/me for a new cookie first, then sent it as the header.
  const after = lab.sent.slice(before).map((item) => item.key);
  expect(after.indexOf("GET /api/me")).toBeLessThan(after.indexOf("POST /api/auth/login"));
  expect(lab.sent.find((item) => item.key === "POST /api/auth/login")?.csrf).toBe(CSRF);
  expectNoPasswordInUrls(lab.sent, page);
  expect(problems).toEqual([]);
});

test("a wrong password is named at the form and nothing else happens", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await fakeLab(page, baseURL, { signedIn: false });
  await page.goto("/sign-in?next=%2Fruns");
  const form = panel(page).getByRole("form", { name: "Sign in" });
  await form.getByLabel("Username").fill("ada");
  await form.getByLabel("Password").fill("not the password");
  await form.getByRole("button", { name: "Sign in" }).click();
  await expect(form.getByRole("alert")).toHaveText("The username or the password is not correct.");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fruns/);
  // The only console message is the browser's note about the refused request.
  expect(problems).toEqual([
    "console: Failed to load resource: the server responded with a status of 401 (Unauthorized)",
  ]);
});

test("a paused sign-in names the wait and its end, and holds the button until then", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await page.clock.install({ time: new Date("2026-12-08T14:00:00Z") });
  const lab = await fakeLab(page, baseURL, { signedIn: false, signInPausedFor: 120 });
  await page.goto("/sign-in");
  const form = panel(page).getByRole("form", { name: "Sign in" });
  await form.getByLabel("Username").fill("ada");
  await form.getByLabel("Password").fill(PASSWORD);
  const button = form.getByRole("button", { name: "Sign in" });
  await button.click();
  // The page clock started at 14:00:00 and runs on while the page loads.
  await expect(form.getByRole("alert")).toHaveText(
    /^Sign-in paused: too many attempts\. Try again in 2 minutes, after 2026-12-08 14:02:0\d UTC\.$/,
  );
  await expect(button).toBeDisabled();
  await expect(page.getByText(PASSWORD)).toHaveCount(0);

  await page.clock.runFor(121_000);
  await expect(button).toBeEnabled();
  await expect(form.getByRole("alert")).toHaveCount(0);
  expect(lab.sent.filter((item) => item.key === "POST /api/auth/login")).toHaveLength(1);
  expectNoPasswordInUrls(lab.sent, page);
  expect(problems).toEqual([
    "console: Failed to load resource: the server responded with a status of 429 (Too Many Requests)",
  ]);
});

test("a suspended account signs in to its account page, which says what is blocked", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await fakeLab(page, baseURL, { signedIn: false, suspended: true });
  await page.goto("/sign-in?next=%2Fruns");
  const form = panel(page).getByRole("form", { name: "Sign in" });
  await form.getByLabel("Username").fill("ada");
  await form.getByLabel("Password").fill(PASSWORD);
  await form.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/account\?hash=sha256$/);
  await expect(page.getByText(/This account is suspended\./)).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();
  await expect(page.getByRole("form", { name: "Change password" })).toHaveCount(0);
  expect(problems).toEqual([]);
});

test("change password: a wrong current password, then the change and its other sessions", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  const lab = await fakeLab(page, baseURL, { signedIn: true });
  await page.goto("/account");
  const form = page.getByRole("form", { name: "Change password" });
  await expect(form.getByText(/signs out every other session/)).toBeVisible();

  await form.getByLabel("Current password").fill("not the password");
  await form.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await form.getByLabel("Confirm new password").fill(NEW_PASSWORD);
  await form.getByRole("button", { name: "Change password" }).click();
  await expect(form.getByText("The current password is not correct.")).toBeVisible();

  await form.getByLabel("Current password").fill(PASSWORD);
  await form.getByRole("button", { name: "Change password" }).click();
  await expect(form.getByText("Password changed. 2 other sessions ended.")).toBeVisible();
  await expect(form.getByLabel("Current password")).toHaveValue("");
  expect(lab.password).toBe(NEW_PASSWORD);
  expectNoPasswordInUrls(lab.sent, page);
  expect(problems).toEqual([
    "console: Failed to load resource: the server responded with a status of 422 (Unprocessable Entity)",
  ]);
});

/** Width of an element in CSS pixels. */
async function widthOf(locator: Locator): Promise<number> {
  return (await locator.boundingBox())?.width ?? 0;
}

/** Rendered lines of a text block: its height over its line height. */
async function linesOf(locator: Locator): Promise<number> {
  return locator.evaluate((element) => {
    const style = getComputedStyle(element);
    return Math.round(element.getBoundingClientRect().height / Number.parseFloat(style.lineHeight));
  });
}

test("one paper panel switches between Sign in and Create account in place", async ({
  page,
  baseURL,
}) => {
  const problems = watchProblems(page, baseURL);
  await fakeLab(page, baseURL, { signedIn: false });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/sign-in?next=%2Fdiff");
  const box = panel(page);
  await expect(box.getByRole("form", { name: "Sign in" })).toBeVisible();
  const style = await box.evaluate((element) => {
    const computed = getComputedStyle(element);
    return {
      background: computed.backgroundColor,
      radius: computed.borderTopLeftRadius,
      shadow: computed.boxShadow,
    };
  });
  expect(style).toEqual({ background: "rgb(255, 255, 255)", radius: "0px", shadow: "none" });
  await expect(page.getByText(/no password reset by email/)).toBeVisible();
  // The two segments touch and the control ends with them: its edge does not run on
  // across the panel as an empty white field.
  const group = page.getByRole("radiogroup", { name: "Sign in or create an account" });
  const labels = group.locator("label");
  const lastRight = await labels.last().evaluate((element) => {
    const box = element.getBoundingClientRect();
    return box.right;
  });
  const groupRight = await group.evaluate((element) => element.getBoundingClientRect().right);
  expect(groupRight - lastRight).toBeLessThanOrEqual(2);

  // Switching changes the address without a reload and keeps next.
  await page.evaluate(() => {
    (window as unknown as { marker: string }).marker = "same document";
  });
  await segment(page, "Create account").click();
  await expect(page).toHaveURL(/\/register\?next=%2Fdiff/);
  const form = box.getByRole("form", { name: "Create account" });
  await expect(form).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { marker?: string }).marker)).toBe(
    "same document",
  );

  // The layout guard: inputs keep a usable width and help text wraps normally.
  for (const label of ["Username", "Confirm password", "Display name (optional)"]) {
    expect(await widthOf(form.getByLabel(label))).toBeGreaterThanOrEqual(320);
  }
  expect(await widthOf(form.getByLabel("Password", { exact: true }))).toBeGreaterThanOrEqual(320);
  for (const hint of [/3–32 characters/, /10–128 characters/, /Optional, at most 64/]) {
    expect(await linesOf(form.getByText(hint))).toBeLessThanOrEqual(3);
  }

  await segment(page, "Sign in").click();
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fdiff/);
  const signIn = box.getByRole("form", { name: "Sign in" });
  for (const label of ["Username", "Password"]) {
    expect(await widthOf(signIn.getByLabel(label))).toBeGreaterThanOrEqual(320);
  }
  expect(problems).toEqual([]);
});

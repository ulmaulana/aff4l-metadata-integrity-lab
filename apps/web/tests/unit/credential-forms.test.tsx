/**
 * Local accounts (ADR 0007): the account rules, the message for every error
 * code of register, sign-in and password change, the CSRF bootstrap and the
 * three forms. API answers are fixtures in the generated schema types; the
 * passwords are test strings.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MeOut, UserOut } from "../../src/api/account";
import { ApiError, MissingCsrfTokenError, NetworkError } from "../../src/api/client";
import {
  ChangePasswordForm,
  RegisterForm,
  SignInForm,
} from "../../src/components/account/CredentialForms";
import {
  credentialError,
  displayNameProblem,
  newPasswordProblem,
  usernameProblem,
  waitSentence,
  type CredentialStep,
} from "../../src/lib/credentials";
import { RegisterPage, SignInPage } from "../../src/pages/AccountPages";
import { routeFetch } from "./api-fixtures";
import { json, renderWithProviders, requestPath, testQueryClient } from "./render-with-providers";

const PASSWORD = "correct horse battery";

const user: UserOut = {
  id: 4,
  username: "ada",
  display_name: "Ada Researcher",
  is_admin: false,
  suspended: false,
  created_at: "2026-11-01T08:00:00Z",
};
const signedIn: MeOut = { signed_in: true, user };
const visitor: MeOut = { signed_in: false, user: null };

function apiError(status: number, code: string, retryAfter?: string): ApiError {
  const headers = new Headers(retryAfter === undefined ? {} : { "Retry-After": retryAfter });
  return new ApiError(
    "POST",
    "/api/auth/login",
    status,
    { error: { code, message: `API says ${code}.`, details: null } },
    headers,
  );
}

function errorAnswer(status: number, code: string, retryAfter?: string) {
  return () =>
    new Response(JSON.stringify({ error: { code, message: `API says ${code}.`, details: null } }), {
      status,
      headers: {
        "Content-Type": "application/json",
        ...(retryAfter === undefined ? {} : { "Retry-After": retryAfter }),
      },
    });
}

let fetchMock: ReturnType<typeof routeFetch>;

function answer(routes: Record<string, unknown>) {
  fetchMock = routeFetch(routes);
  vi.stubGlobal("fetch", fetchMock);
}

function calls(): string[] {
  return fetchMock.mock.calls.map(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}`,
  );
}

function sent(key: string): { body: unknown; headers: Headers; url: string } {
  const call = fetchMock.mock.calls.find(
    ([input, init]) => `${(init?.method ?? "GET").toUpperCase()} ${requestPath(input)}` === key,
  );
  if (call === undefined) throw new Error(`${key} was not requested`);
  const [input, init] = call;
  return {
    body: typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined,
    headers: new Headers(init?.headers),
    url: requestPath(input),
  };
}

const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);

function type(label: string, value: string) {
  fireEvent.change(field(label), { target: { value } });
}

/** The message shown under a field, read through its aria-describedby. */
function fieldError(label: string): string | null {
  const input = field(label);
  if (input.getAttribute("aria-invalid") !== "true") return null;
  const ids = (input.getAttribute("aria-describedby") ?? "").split(" ");
  const last = ids.at(-1);
  return last === undefined ? null : (document.getElementById(last)?.textContent ?? null);
}

function clearCsrfCookie() {
  document.cookie = "coverage_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
}

beforeEach(() => {
  document.cookie = "coverage_csrf=test-csrf; path=/";
});

afterEach(() => {
  clearCsrfCookie();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("account rules", () => {
  it.each([
    ["ada", null],
    ["Ada_Lovelace-1", null],
    ["  ada  ", null],
    ["", "Enter a username."],
    ["ab", "A username"],
    ["_ada", "A username"],
    ["ada.l", "A username"],
    ["a".repeat(33), "A username"],
  ])("username %j", (value, expected) => {
    const problem = usernameProblem(value);
    if (expected === null) expect(problem).toBeNull();
    else expect(problem).toContain(expected);
  });

  it("checks new passwords by length in characters and against the username", () => {
    expect(newPasswordProblem("", "ada")).toBe("Enter a password.");
    expect(newPasswordProblem("short", "ada")).toContain("at least 10 characters");
    expect(newPasswordProblem("x".repeat(129), "ada")).toContain("at most 128 characters");
    expect(newPasswordProblem("x".repeat(128), "ada")).toBeNull();
    // Ten characters outside the Basic Multilingual Plane are ten characters, not twenty.
    expect(newPasswordProblem("😀".repeat(10), "ada")).toBeNull();
    expect(newPasswordProblem("Ada_Lovelace", "ada_lovelace")).toBe(
      "The password must not be the same as the username.",
    );
    expect(newPasswordProblem(PASSWORD, "ada")).toBeNull();
  });

  it("allows an empty display name and refuses a long or invisible one", () => {
    expect(displayNameProblem("")).toBeNull();
    expect(displayNameProblem("Ada Researcher")).toBeNull();
    expect(displayNameProblem("x".repeat(65))).toContain("at most 64");
    expect(displayNameProblem("Ada‮Re")).toContain("at most 64");
  });

  it.each([
    [null, "Try again later."],
    [1, "Try again in 1 second."],
    [45, "Try again in 45 seconds."],
    [60, "Try again in 1 minute."],
    [61, "Try again in 2 minutes."],
    [900, "Try again in 15 minutes."],
  ])("Retry-After %j reads %j", (seconds, sentence) => {
    expect(waitSentence(seconds)).toBe(sentence);
  });
});

describe("credentialError", () => {
  it.each<[CredentialStep, number, string, string, string]>([
    ["register", 409, "username_taken", "username", "This username is taken."],
    ["register", 422, "username_invalid", "username", "A username has 3–32 characters"],
    ["register", 422, "username_reserved", "username", "This username is reserved."],
    ["register", 422, "password_too_short", "password", "at least 10 characters"],
    ["register", 422, "password_too_long", "password", "at most 128 characters"],
    ["register", 422, "password_matches_username", "password", "same as the username"],
    ["register", 422, "display_name_invalid", "displayName", "display name"],
    ["register", 422, "invalid_request", "form", "could not read the form"],
    ["sign-in", 401, "invalid_credentials", "form", "username or the password is not correct"],
    ["sign-in", 422, "invalid_request", "form", "could not read the form"],
    ["sign-in", 403, "csrf_failed", "form", "request check failed"],
    ["sign-in", 403, "origin_mismatch", "form", "came from another site"],
    ["change-password", 422, "current_password_invalid", "currentPassword", "not correct"],
    ["change-password", 422, "password_too_short", "newPassword", "at least 10 characters"],
    ["change-password", 422, "password_too_long", "newPassword", "at most 128 characters"],
    ["change-password", 422, "password_matches_username", "newPassword", "same as the username"],
    ["change-password", 401, "sign_in_required", "form", "Sign in again"],
    ["change-password", 403, "csrf_failed", "form", "request check failed"],
    ["change-password", 403, "account_suspended", "form", "suspended"],
  ])("%s %i %s goes to %s", (step, status, code, place, text) => {
    const placed = credentialError(apiError(status, code), step);
    expect(placed.field).toBe(place);
    expect(placed.message).toContain(text);
    expect(placed.message).not.toContain("API says");
  });

  it("names the paused step, the wait and the time it ends, from Retry-After", () => {
    const now = Date.parse("2026-12-08T14:00:00Z");
    const until = now + 600_000;
    expect(credentialError(apiError(429, "too_many_attempts", "600"), "sign-in", now)).toEqual({
      field: "form",
      message:
        "Sign-in paused: too many attempts. Try again in 10 minutes, after 2026-12-08 14:10:00 UTC.",
      pausedUntil: until,
    });
    expect(credentialError(apiError(429, "too_many_attempts", "45"), "register", now)).toEqual({
      field: "form",
      message:
        "Registration paused: too many attempts. Try again in 45 seconds, after 2026-12-08 14:00:45 UTC.",
      pausedUntil: now + 45_000,
    });
    expect(
      credentialError(apiError(429, "too_many_attempts", "60"), "change-password", now).message,
    ).toBe(
      "Password changes paused: too many attempts. Try again in 1 minute, after 2026-12-08 14:01:00 UTC.",
    );
    // Without Retry-After there is no end to show, and nothing is held disabled.
    expect(credentialError(apiError(429, "too_many_attempts"), "sign-in", now)).toEqual({
      field: "form",
      message: "Sign-in paused: too many attempts. Try again later.",
    });
  });

  it("pauses on the address-wide rate limit too", () => {
    const now = Date.parse("2026-12-08T14:00:00Z");
    expect(credentialError(apiError(429, "rate_limited", "30"), "sign-in", now)).toEqual({
      field: "form",
      message:
        "Too many requests from this address in one minute. Try again in 30 seconds, after 2026-12-08 14:00:30 UTC.",
      pausedUntil: now + 30_000,
    });
  });

  it("names a missing cookie, an unreachable lab and an unknown code", () => {
    expect(
      credentialError(new MissingCsrfTokenError("POST", "/api/auth/login"), "sign-in").message,
    ).toContain("cookie is missing");
    expect(
      credentialError(new NetworkError("POST", "/api/auth/login", { cause: null }), "sign-in")
        .message,
    ).toContain("could not be reached");
    expect(credentialError(apiError(500, "internal_error"), "sign-in")).toEqual({
      field: "form",
      message: "API says internal_error.",
    });
  });
});

describe("SignInForm", () => {
  function renderForm(next = "/coverage/3") {
    return renderWithProviders(<SignInForm next={next} />, { path: "/sign-in" });
  }

  it("asks for both fields before anything is sent", () => {
    answer({});
    renderForm();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(fieldError("Username")).toBe("Enter your username.");
    expect(fieldError("Password")).toBe("Enter your password.");
    expect(calls()).toEqual([]);
  });

  it("signs in with the CSRF header, then goes to the safe next path", async () => {
    answer({ "POST /api/auth/login": signedIn });
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const log = vi.spyOn(console, "log");
    const { router, client } = renderForm();
    type("Username", " ada ");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/coverage/3");
    });
    const request = sent("POST /api/auth/login");
    expect(request.body).toEqual({ username: "ada", password: PASSWORD });
    expect(request.headers.get("X-CSRF-Token")).toBe("test-csrf");
    expect(request.url).toBe("/api/auth/login");
    // The password stays out of the address, the cache, storage and the console.
    expect(router.state.location.search).toBe("");
    expect(
      JSON.stringify(
        client
          .getQueryCache()
          .getAll()
          .map((query) => query.queryKey),
      ),
    ).not.toContain(PASSWORD);
    expect(client.getQueryData(["me"])).toEqual(signedIn);
    expect(setItem).not.toHaveBeenCalled();
    expect(log).not.toHaveBeenCalled();
  });

  it("asks GET /api/me for the CSRF cookie first when it is missing", async () => {
    clearCsrfCookie();
    answer({
      "GET /api/me": () => {
        document.cookie = "coverage_csrf=fresh-token; path=/";
        return json(visitor);
      },
      "POST /api/auth/login": signedIn,
    });
    const { router } = renderForm("/containers");
    type("Username", "ada");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/containers");
    });
    expect(calls()).toEqual(["GET /api/me", "POST /api/auth/login"]);
    expect(sent("POST /api/auth/login").headers.get("X-CSRF-Token")).toBe("fresh-token");
  });

  it.each([
    [401, "invalid_credentials", undefined, "The username or the password is not correct."],
    [403, "csrf_failed", undefined, "The request check failed. Reload the page and try again."],
    [403, "origin_mismatch", undefined, "came from another site"],
    [422, "invalid_request", undefined, "could not read the form"],
  ])("shows %i %s at the form level", async (status, code, retryAfter, text) => {
    answer({ "POST /api/auth/login": errorAnswer(status, code, retryAfter) });
    const { router } = renderForm();
    type("Username", "ada");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toContain(text);
    expect(router.state.location.pathname).toBe("/sign-in");
  });
});

describe("SignInForm pauses and suspended accounts", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("holds the form paused until Retry-After has passed, then lets it be sent again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: Date.parse("2026-12-08T14:00:00Z") });
    answer({ "POST /api/auth/login": errorAnswer(429, "too_many_attempts", "120") });
    renderWithProviders(<SignInForm next="/containers" />, { path: "/sign-in" });
    type("Username", "ada");
    type("Password", PASSWORD);
    const button = screen.getByRole<HTMLButtonElement>("button", { name: "Sign in" });
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Sign-in paused: too many attempts. Try again in 2 minutes, after 2026-12-08 14:02:00 UTC.",
    );
    expect(button.disabled).toBe(true);
    // The password is never part of what the form shows.
    expect(document.body.textContent).not.toContain(PASSWORD);

    await vi.advanceTimersByTimeAsync(119_000);
    expect(button.disabled).toBe(true);
    await vi.advanceTimersByTimeAsync(2_000);
    await waitFor(() => {
      expect(button.disabled).toBe(false);
    });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("after the pause, the next answer replaces the pause message", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let attempt = 0;
    answer({
      "POST /api/auth/login": () => {
        attempt += 1;
        return attempt === 1
          ? errorAnswer(429, "too_many_attempts", "1")()
          : errorAnswer(401, "invalid_credentials")();
      },
    });
    renderWithProviders(<SignInForm next="/containers" />, { path: "/sign-in" });
    type("Username", "ada");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Sign-in paused");
    await vi.advanceTimersByTimeAsync(1_500);
    const button = screen.getByRole<HTMLButtonElement>("button", { name: "Sign in" });
    await waitFor(() => {
      expect(button.disabled).toBe(false);
    });
    fireEvent.click(button);
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toBe(
        "The username or the password is not correct.",
      );
    });
  });

  it("stays paused through a Retry-After longer than a browser timer can wait", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: Date.parse("2026-12-08T14:00:00Z") });
    // 30 days: more than the 2^31 - 1 ms a setTimeout holds before it fires at once.
    answer({ "POST /api/auth/login": errorAnswer(429, "too_many_attempts", "2592000") });
    renderWithProviders(<SignInForm next="/containers" />, { path: "/sign-in" });
    type("Username", "ada");
    type("Password", PASSWORD);
    const button = screen.getByRole<HTMLButtonElement>("button", { name: "Sign in" });
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toContain(
      "after 2027-01-07 14:00:00 UTC.",
    );
    await vi.advanceTimersByTimeAsync(1_000);
    expect(button.disabled).toBe(true);
    await vi.advanceTimersByTimeAsync(29 * 24 * 3600 * 1000);
    expect(button.disabled).toBe(true);
    await vi.advanceTimersByTimeAsync(24 * 3600 * 1000);
    await waitFor(() => {
      expect(button.disabled).toBe(false);
    });
  });

  it("takes a suspended account to its account page instead of next", async () => {
    answer({
      "POST /api/auth/login": { signed_in: true, user: { ...user, suspended: true } },
    });
    const { router } = renderWithProviders(<SignInForm next="/runs" />, { path: "/sign-in" });
    type("Username", "ada");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/account");
    });
  });
});

describe("RegisterForm", () => {
  function renderForm(next = "/containers") {
    return renderWithProviders(<RegisterForm next={next} />, { path: "/register" });
  }

  function fill(values: Partial<Record<string, string>> = {}) {
    type("Username", values.username ?? "ada");
    type("Password", values.password ?? PASSWORD);
    type("Confirm password", values.confirm ?? values.password ?? PASSWORD);
    type("Display name (optional)", values.displayName ?? "");
  }

  const submit = () => {
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  };

  it("explains every rule before submit", () => {
    answer({});
    renderForm();
    const form = screen.getByRole("form", { name: "Create account" });
    expect(within(form).getByText(/3–32 characters: a–z, 0–9, _ and -/)).toBeDefined();
    expect(within(form).getByText(/10–128 characters, not the same as the username/)).toBeDefined();
    expect(within(form).getByText(/Optional, at most 64 characters/)).toBeDefined();
  });

  it("checks every field in the browser and sends nothing while one is wrong", () => {
    answer({});
    renderForm();
    fill({ username: "a!", password: "short", confirm: "other", displayName: "x".repeat(65) });
    submit();
    expect(fieldError("Username")).toContain("A username has 3–32 characters");
    expect(fieldError("Password")).toContain("at least 10 characters");
    expect(fieldError("Confirm password")).toBe("The two passwords do not match.");
    expect(fieldError("Display name (optional)")).toContain("at most 64");
    expect(calls()).toEqual([]);
  });

  it("refuses a password equal to the username before submit", () => {
    answer({});
    renderForm();
    fill({ username: "ada_lovelace", password: "Ada_Lovelace" });
    submit();
    expect(fieldError("Password")).toBe("The password must not be the same as the username.");
    expect(calls()).toEqual([]);
  });

  it("creates the account, leaves out an empty display name and goes on signed in", async () => {
    answer({ "POST /api/auth/register": () => json(signedIn, 201) });
    const { router, client } = renderForm("/coverage");
    fill();
    submit();
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/coverage");
    });
    expect(sent("POST /api/auth/register").body).toEqual({ username: "ada", password: PASSWORD });
    expect(sent("POST /api/auth/register").headers.get("X-CSRF-Token")).toBe("test-csrf");
    expect(client.getQueryData(["me"])).toEqual(signedIn);
    expect(client.getMutationCache().getAll()).toHaveLength(0);
  });

  it("sends a display name when one is given", async () => {
    answer({ "POST /api/auth/register": () => json(signedIn, 201) });
    const { router } = renderForm();
    fill({ displayName: "  Ada Researcher " });
    submit();
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/containers");
    });
    expect(sent("POST /api/auth/register").body).toEqual({
      username: "ada",
      password: PASSWORD,
      display_name: "Ada Researcher",
    });
  });

  it("asks GET /api/me for the CSRF cookie first when it is missing", async () => {
    clearCsrfCookie();
    answer({
      "GET /api/me": () => {
        document.cookie = "coverage_csrf=fresh-token; path=/";
        return json(visitor);
      },
      "POST /api/auth/register": () => json(signedIn, 201),
    });
    const { router } = renderForm();
    fill();
    submit();
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/containers");
    });
    expect(calls()).toEqual(["GET /api/me", "POST /api/auth/register"]);
    expect(sent("POST /api/auth/register").headers.get("X-CSRF-Token")).toBe("fresh-token");
  });

  it.each([
    [409, "username_taken", "Username", "This username is taken. Choose another."],
    [422, "username_invalid", "Username", "A username has 3–32 characters"],
    [422, "username_reserved", "Username", "This username is reserved. Choose another."],
    [422, "password_too_short", "Password", "at least 10 characters"],
    [422, "password_too_long", "Password", "at most 128 characters"],
    [422, "password_matches_username", "Password", "same as the username"],
    [422, "display_name_invalid", "Display name (optional)", "display name"],
  ])("shows %i %s next to %s", async (status, code, label, text) => {
    answer({ "POST /api/auth/register": errorAnswer(status, code) });
    const { router } = renderForm();
    fill();
    submit();
    await waitFor(() => {
      expect(fieldError(label)).toContain(text);
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(router.state.location.pathname).toBe("/register");
  });

  it.each([
    [429, "too_many_attempts", "30", "Registration paused: too many attempts. Try again in 30"],
    [403, "csrf_failed", undefined, "The request check failed."],
    [403, "origin_mismatch", undefined, "came from another site"],
    [422, "invalid_request", undefined, "could not read the form"],
  ])("shows %i %s at the form level", async (status, code, retryAfter, text) => {
    answer({ "POST /api/auth/register": errorAnswer(status, code, retryAfter) });
    renderForm();
    fill();
    submit();
    expect((await screen.findByRole("alert")).textContent).toContain(text);
  });
});

describe("ChangePasswordForm", () => {
  const NEW_PASSWORD = "a brand new passphrase";

  function renderForm() {
    return renderWithProviders(<ChangePasswordForm username="ada" />, { path: "/account" });
  }

  function fill(current = PASSWORD, next = NEW_PASSWORD, confirm = next) {
    type("Current password", current);
    type("New password", next);
    type("Confirm new password", confirm);
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
  }

  it("says that other sessions end", () => {
    answer({});
    renderForm();
    expect(screen.getByText(/signs out every other session/)).toBeDefined();
  });

  it("checks the fields in the browser first", () => {
    answer({});
    renderForm();
    fill("", "ada", "other");
    expect(fieldError("Current password")).toBe("Enter your current password.");
    expect(fieldError("New password")).toContain("at least 10 characters");
    expect(fieldError("Confirm new password")).toBe("The two passwords do not match.");
    expect(calls()).toEqual([]);
  });

  it("changes the password, clears the fields and says how many sessions ended", async () => {
    answer({ "POST /api/account/password": { changed: true, other_sessions_ended: 2 } });
    const { client } = renderForm();
    fill();
    expect(await screen.findByText("Password changed. 2 other sessions ended.")).toBeDefined();
    expect(sent("POST /api/account/password").body).toEqual({
      current_password: PASSWORD,
      new_password: NEW_PASSWORD,
    });
    expect(sent("POST /api/account/password").headers.get("X-CSRF-Token")).toBe("test-csrf");
    for (const label of ["Current password", "New password", "Confirm new password"]) {
      expect(field(label).value).toBe("");
    }
    await waitFor(() => {
      expect(client.getMutationCache().getAll()).toHaveLength(0);
    });
  });

  it("says when no other session was open", async () => {
    answer({ "POST /api/account/password": { changed: true, other_sessions_ended: 0 } });
    renderForm();
    fill();
    expect(await screen.findByText("Password changed. No other session was open.")).toBeDefined();
  });

  it.each([
    [422, "current_password_invalid", "Current password", "The current password is not correct."],
    [422, "password_too_short", "New password", "at least 10 characters"],
    [422, "password_too_long", "New password", "at most 128 characters"],
    [422, "password_matches_username", "New password", "same as the username"],
  ])("shows %i %s next to %s", async (status, code, label, text) => {
    answer({ "POST /api/account/password": errorAnswer(status, code) });
    renderForm();
    fill();
    await waitFor(() => {
      expect(fieldError(label)).toContain(text);
    });
  });

  it.each([
    [429, "too_many_attempts", "240", "Password changes paused: too many attempts. Try again in 4"],
    [401, "sign_in_required", undefined, "Your session has ended. Sign in again."],
    [403, "csrf_failed", undefined, "The request check failed."],
    [403, "account_suspended", undefined, "This account is suspended"],
  ])("shows %i %s at the form level", async (status, code, retryAfter, text) => {
    answer({ "POST /api/account/password": errorAnswer(status, code, retryAfter) });
    renderForm();
    fill();
    expect((await screen.findByRole("alert")).textContent).toContain(text);
  });
});

describe("the auth panel on /sign-in and /register", () => {
  /** Both pages in one router, so the segments can switch between them. */
  function renderAuth(path: string, cachedMe?: { me: MeOut; ageMs: number }) {
    const client = testQueryClient();
    if (cachedMe !== undefined) {
      client.setQueryData(["me"], cachedMe.me, { updatedAt: Date.now() - cachedMe.ageMs });
    }
    const router = createMemoryRouter(
      [
        { path: "/sign-in", element: <SignInPage /> },
        { path: "/register", element: <RegisterPage /> },
        { path: "*", element: <p>Elsewhere</p> },
      ],
      { initialEntries: [path] },
    );
    render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    return { router, client };
  }

  const panel = () => screen.getByRole("region", { name: "Sign in or create an account" });
  const segments = () => screen.getByRole("radiogroup", { name: "Sign in or create an account" });

  it("opens the Sign in segment on /sign-in, with the operator reset below the panel", async () => {
    answer({ "GET /api/me": visitor });
    renderAuth("/sign-in?next=%2Fcoverage%2F3");
    const form = await screen.findByRole("form", { name: "Sign in" });
    expect(panel().contains(form)).toBe(true);
    expect(panel().className).toContain("bg-on-primary");
    expect(panel().className).toContain("rounded-none");
    expect(
      within(segments()).getByRole<HTMLInputElement>("radio", { name: "Sign in" }).checked,
    ).toBe(true);
    expect(within(form).getByRole("button", { name: "Sign in" }).className).toContain("bg-primary");
    const reset = screen.getByText(/no password reset by email/);
    expect(panel().contains(reset)).toBe(false);
    expect(reset.textContent).toContain("the project owner resets it");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Sign in");
    expect(document.body.textContent).not.toMatch(/GitHub|Google/);
  });

  it("opens the Create account segment on /register", async () => {
    answer({ "GET /api/me": visitor });
    renderAuth("/register");
    const form = await screen.findByRole("form", { name: "Create account" });
    expect(panel().contains(form)).toBe(true);
    expect(
      within(segments()).getByRole<HTMLInputElement>("radio", { name: "Create account" }).checked,
    ).toBe(true);
    expect(within(form).getByRole("button", { name: "Create account" }).className).toContain(
      "bg-primary",
    );
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Create account");
  });

  it("switches forms in place, changes the address and keeps next", async () => {
    answer({ "GET /api/me": visitor });
    const { router } = renderAuth("/sign-in?next=%2Fdiff");
    await screen.findByRole("form", { name: "Sign in" });

    fireEvent.click(within(segments()).getByRole("radio", { name: "Create account" }));
    expect(await screen.findByRole("form", { name: "Create account" })).toBeDefined();
    expect(router.state.location.pathname).toBe("/register");
    expect(router.state.location.search).toBe("?next=%2Fdiff");
    expect(screen.queryByRole("form", { name: "Sign in" })).toBeNull();

    fireEvent.click(within(segments()).getByRole("radio", { name: "Sign in" }));
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeDefined();
    expect(router.state.location.pathname).toBe("/sign-in");
    expect(router.state.location.search).toBe("?next=%2Fdiff");
    // The same session answer: no second /api/me while switching.
    expect(calls()).toEqual(["GET /api/me"]);
  });

  it("never returns to another site, and goes to Containers without a next path", async () => {
    answer({ "GET /api/me": visitor, "POST /api/auth/login": signedIn });
    const { router } = renderAuth("/sign-in?next=%2F%2Fevil.example");
    await screen.findByRole("form", { name: "Sign in" });
    type("Username", "ada");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/containers");
    });
  });

  /**
   * GET /api/me as the server answers it, signed in once a sign-in or registration
   * succeeded, and as slowly as a network: the page renders the new session
   * before the session check that follows the sign-in returns.
   */
  const slowSession = (session: () => MeOut) => () =>
    new Promise<Response>((resolve) => {
      setTimeout(() => {
        resolve(json(session()));
      }, 30);
    });

  it("goes on to next after the session changes, instead of replacing the form", async () => {
    let session: MeOut = visitor;
    answer({
      "GET /api/me": slowSession(() => session),
      "POST /api/auth/login": () => {
        session = signedIn;
        return json(signedIn);
      },
    });
    const { router, client } = renderAuth("/sign-in?next=%2Fdiff");
    await screen.findByRole("form", { name: "Sign in" });
    type("Username", "ada");
    type("Password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/diff");
    });
    expect(client.getQueryData(["me"])).toEqual(signedIn);
    expect(screen.queryByText(/You are signed in as/)).toBeNull();
  });

  it("goes on to next after creating an account, with the session already changed", async () => {
    let session: MeOut = visitor;
    answer({
      "GET /api/me": slowSession(() => session),
      "POST /api/auth/register": () => {
        session = signedIn;
        return json(signedIn, 201);
      },
    });
    const { router } = renderAuth("/register");
    await screen.findByRole("form", { name: "Create account" });
    type("Username", "ada");
    type("Password", PASSWORD);
    type("Confirm password", PASSWORD);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/containers");
    });
    expect(screen.queryByText(/You are signed in as/)).toBeNull();
  });

  it("tells a signed-in user where to continue instead of showing the panel", async () => {
    answer({ "GET /api/me": signedIn });
    renderAuth("/register");
    expect(await screen.findByText("You are signed in as Ada Researcher.")).toBeDefined();
    expect(screen.getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/containers");
    expect(screen.queryByRole("region", { name: "Sign in or create an account" })).toBeNull();
  });

  it("decides on the session check made on arrival, not on an old cached answer", async () => {
    // Signed in from another tab: this tab still holds an old "signed out" answer.
    answer({ "GET /api/me": slowSession(() => signedIn) });
    renderAuth("/sign-in", { me: visitor, ageMs: 60_000 });
    expect(await screen.findByText("You are signed in as Ada Researcher.")).toBeDefined();
    expect(screen.queryByRole("form", { name: "Sign in" })).toBeNull();
    expect(calls()).toEqual(["GET /api/me"]);
  });

  it("uses a fresh cached answer at once, without asking again", async () => {
    answer({ "GET /api/me": signedIn });
    renderAuth("/sign-in", { me: visitor, ageMs: 0 });
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeDefined();
    expect(calls()).toEqual([]);
  });
});

/**
 * The account rules the forms explain before submit, and the plain message for
 * every error code of the register, sign-in and password-change routes
 * (docs/adr/0007-local-accounts.md). The api checks the same rules
 * (coverage_db.credentials) and stays the authority; these checks only save a
 * round trip. Nothing here keeps, logs or sends a password.
 */
import { ApiError, MissingCsrfTokenError, NetworkError } from "../api/client";
import { formatTimestamp } from "./time";

export const USERNAME_MIN = 3;
export const USERNAME_MAX = 32;
export const PASSWORD_MIN = 10;
export const PASSWORD_MAX = 128;
export const DISPLAY_NAME_MAX = 64;

const USERNAME_PATTERN = /^[a-z0-9][a-z0-9_-]{2,31}$/i;

export const USERNAME_RULE = `${String(USERNAME_MIN)}–${String(USERNAME_MAX)} characters: a–z, 0–9, _ and -, starting with a letter or digit. Upper and lower case count as the same; a few names are reserved.`;
export const PASSWORD_RULE = `${String(PASSWORD_MIN)}–${String(PASSWORD_MAX)} characters, not the same as the username.`;
export const DISPLAY_NAME_RULE = `Optional, at most ${String(DISPLAY_NAME_MAX)} characters. Shown instead of the username; left empty, the username is shown.`;

/** Characters as the api counts them: Unicode code points after NFKC. */
function characterCount(value: string): number {
  // A surrogate pair is one code point: count it once.
  return value.normalize("NFKC").replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, "_").length;
}

/** What is wrong with a new username, or null when it follows the rules. */
export function usernameProblem(raw: string): string | null {
  const value = raw.trim();
  if (value === "") return "Enter a username.";
  if (!USERNAME_PATTERN.test(value)) return USERNAME_MESSAGE;
  return null;
}

/** What is wrong with a new password for `username`, or null when it follows the rules. */
export function newPasswordProblem(password: string, username: string): string | null {
  if (password === "") return "Enter a password.";
  const length = characterCount(password);
  if (length < PASSWORD_MIN) return PASSWORD_MESSAGES.password_too_short;
  if (length > PASSWORD_MAX) return PASSWORD_MESSAGES.password_too_long;
  const name = username.trim();
  if (name !== "" && password.normalize("NFKC").toLowerCase() === name.toLowerCase()) {
    return PASSWORD_MESSAGES.password_matches_username;
  }
  return null;
}

/** What is wrong with an optional display name, or null when it is allowed. */
export function displayNameProblem(raw: string): string | null {
  const value = raw.trim().normalize("NFKC").trim();
  if (value === "") return null;
  // Control, format and other invisible characters (Unicode category C) are refused.
  if (characterCount(value) > DISPLAY_NAME_MAX || /\p{C}/u.test(value)) {
    return DISPLAY_NAME_MESSAGE;
  }
  return null;
}

const USERNAME_MESSAGE = `A username has ${String(USERNAME_MIN)}–${String(USERNAME_MAX)} characters from a–z, 0–9, _ and -, and starts with a letter or digit.`;

const PASSWORD_MESSAGES = {
  password_too_short: `The password is too short: use at least ${String(PASSWORD_MIN)} characters.`,
  password_too_long: `The password is too long: use at most ${String(PASSWORD_MAX)} characters.`,
  password_matches_username: "The password must not be the same as the username.",
} as const;

const DISPLAY_NAME_MESSAGE = `Use at most ${String(DISPLAY_NAME_MAX)} visible characters for the display name, or leave it empty.`;

/** The field an error belongs to; `form` errors are shown above the button. */
export type CredentialField =
  "username" | "password" | "displayName" | "currentPassword" | "newPassword" | "form";

/** One error, placed next to the field it is about. */
export interface CredentialError {
  field: CredentialField;
  message: string;
  /**
   * When a 429 paused the form: the instant (epoch milliseconds) from which it
   * may be sent again, from Retry-After. The form stays disabled until then.
   */
  pausedUntil?: number;
}

/** "in 45 seconds" or "in 3 minutes", from a wait in seconds. */
function waitPhrase(seconds: number): string {
  if (seconds < 60) {
    const whole = Math.max(1, Math.ceil(seconds));
    return `in ${String(whole)} ${whole === 1 ? "second" : "seconds"}`;
  }
  const minutes = Math.ceil(seconds / 60);
  return `in ${String(minutes)} ${minutes === 1 ? "minute" : "minutes"}`;
}

/** "Try again in 45 seconds." or "Try again in 3 minutes.", from Retry-After in seconds. */
export function waitSentence(seconds: number | null): string {
  return seconds === null ? "Try again later." : `Try again ${waitPhrase(seconds)}.`;
}

/** Which form failed; the same code can mean a different field in each. */
export type CredentialStep = "register" | "sign-in" | "change-password";

/** What a 429 `too_many_attempts` pauses, as the api names it in its message. */
const PAUSED_STEP: Readonly<Record<CredentialStep, string>> = {
  "sign-in": "Sign-in paused",
  register: "Registration paused",
  "change-password": "Password changes paused",
};

/**
 * A 429 placed at the form level: what was paused, how long to wait and the
 * instant the pause ends (YYYY-MM-DD HH:MM:SS UTC), from Retry-After.
 */
function paused(lead: string, seconds: number | null, now: number): CredentialError {
  if (seconds === null) return { field: "form", message: `${lead} Try again later.` };
  const until = now + Math.max(1, Math.ceil(seconds)) * 1000;
  return {
    field: "form",
    message: `${lead} Try again ${waitPhrase(seconds)}, after ${formatTimestamp(new Date(until).toISOString())}.`,
    pausedUntil: until,
  };
}

/**
 * The message and field for an error from POST /api/auth/register,
 * POST /api/auth/login or POST /api/account/password. Codes the api documents
 * get a plain sentence; anything else falls back to the api's own message.
 */
export function credentialError(
  error: unknown,
  step: CredentialStep,
  now: number = Date.now(),
): CredentialError {
  const passwordField: CredentialField = step === "change-password" ? "newPassword" : "password";
  if (error instanceof MissingCsrfTokenError) {
    return {
      field: "form",
      message: "The request check cookie is missing. Reload the page and try again.",
    };
  }
  if (error instanceof NetworkError) {
    return { field: "form", message: "The lab could not be reached. Check the connection." };
  }
  if (!(error instanceof ApiError)) {
    return { field: "form", message: "The lab's answer could not be read. Try again." };
  }
  switch (error.code) {
    case "username_taken":
      return { field: "username", message: "This username is taken. Choose another." };
    case "username_invalid":
      return { field: "username", message: USERNAME_MESSAGE };
    case "username_reserved":
      return { field: "username", message: "This username is reserved. Choose another." };
    case "password_too_short":
    case "password_too_long":
    case "password_matches_username":
      return { field: passwordField, message: PASSWORD_MESSAGES[error.code] };
    case "display_name_invalid":
      return { field: "displayName", message: DISPLAY_NAME_MESSAGE };
    case "current_password_invalid":
      return { field: "currentPassword", message: "The current password is not correct." };
    case "invalid_credentials":
      return {
        field: "form",
        message: "The username or the password is not correct.",
      };
    case "too_many_attempts":
      return paused(`${PAUSED_STEP[step]}: too many attempts.`, error.retryAfterSeconds, now);
    case "rate_limited":
      return paused(
        "Too many requests from this address in one minute.",
        error.retryAfterSeconds,
        now,
      );
    case "invalid_request":
      return {
        field: "form",
        message: "The lab could not read the form. Check every field and try again.",
      };
    case "csrf_failed":
      return {
        field: "form",
        message: "The request check failed. Reload the page and try again.",
      };
    case "origin_mismatch":
      return {
        field: "form",
        message: "The request came from another site and was refused. Open the lab directly.",
      };
    case "account_suspended":
      return {
        field: "form",
        message: "This account is suspended; its password cannot be changed.",
      };
    case "sign_in_required":
      return { field: "form", message: "Your session has ended. Sign in again." };
    default:
      return {
        field: "form",
        message:
          error.code === null ? `The lab answered HTTP ${String(error.status)}.` : error.message,
      };
  }
}

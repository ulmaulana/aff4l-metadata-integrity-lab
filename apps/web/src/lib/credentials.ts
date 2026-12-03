/**
 * Client-side credential rules and error mapping for local registration,
 * sign-in and password change. The API enforces the same rules in
 * coverage_db.credentials and stays the authority.
 */
import { ApiError, MissingCsrfTokenError, NetworkError } from "../api/client";

export const USERNAME_MIN = 3;
export const USERNAME_MAX = 32;
export const PASSWORD_MIN = 10;
export const PASSWORD_MAX = 128;
export const DISPLAY_NAME_MAX = 64;

const USERNAME_PATTERN = /^[a-z0-9][a-z0-9_-]{2,31}$/i;

export const USERNAME_RULE = `${String(USERNAME_MIN)}–${String(USERNAME_MAX)} characters: a–z, 0–9, _ and -, starting with a letter or digit. Upper and lower case count as the same; a few names are reserved.`;
export const PASSWORD_RULE = `${String(PASSWORD_MIN)}–${String(PASSWORD_MAX)} characters, not the same as the username.`;
export const DISPLAY_NAME_RULE = `Optional, at most ${String(DISPLAY_NAME_MAX)} characters. Shown instead of the username; left empty, the username is shown.`;

const USERNAME_MESSAGE = `A username has ${String(USERNAME_MIN)}–${String(USERNAME_MAX)} characters from a–z, 0–9, _ and -, and starts with a letter or digit.`;

const PASSWORD_MESSAGES = {
  password_too_short: `The password is too short: use at least ${String(PASSWORD_MIN)} characters.`,
  password_too_long: `The password is too long: use at most ${String(PASSWORD_MAX)} characters.`,
  password_matches_username: "The password must not be the same as the username.",
} as const;

const DISPLAY_NAME_MESSAGE = `Use at most ${String(DISPLAY_NAME_MAX)} visible characters for the display name, or leave it empty.`;

function characterCount(value: string): number {
  return value.normalize("NFKC").replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, "_").length;
}

export function usernameProblem(raw: string): string | null {
  const value = raw.trim();
  if (value === "") return "Enter a username.";
  if (!USERNAME_PATTERN.test(value)) return USERNAME_MESSAGE;
  return null;
}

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

export function displayNameProblem(raw: string): string | null {
  const value = raw.trim().normalize("NFKC").trim();
  if (value === "") return null;
  if (characterCount(value) > DISPLAY_NAME_MAX || /\p{C}/u.test(value)) {
    return DISPLAY_NAME_MESSAGE;
  }
  return null;
}

export type CredentialField =
  "username" | "password" | "displayName" | "currentPassword" | "newPassword" | "form";

export interface CredentialError {
  field: CredentialField;
  message: string;
}

export type CredentialStep = "register" | "sign-in" | "change-password";

/** Safe same-site return path for `next`. */
export function safeNextPath(raw: string | null, fallback = "/containers"): string {
  if (
    raw === null ||
    raw === "" ||
    !raw.startsWith("/") ||
    raw.startsWith("//") ||
    raw.includes("\\") ||
    raw.startsWith("/api")
  ) {
    return fallback;
  }
  return raw;
}

export function credentialError(error: unknown, step: CredentialStep): CredentialError {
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
      return { field: "form", message: "The username or the password is not correct." };
    case "too_many_attempts":
      return { field: "form", message: error.message };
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

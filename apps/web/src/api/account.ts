/**
 * The session and the account (PRD F1): who is signed in, registration and
 * sign-in with a username and a password (ADR 0007), password change,
 * sign-out, usage against quota, export and deletion. Sessions are
 * server-side; the browser only holds the HttpOnly session cookie and the CSRF
 * cookie that GET /api/me sets.
 *
 * Passwords only ever travel in the JSON body of one POST: never in a URL, a
 * query key, browser storage or a log, and the mutations that send them are
 * dropped from the cache as soon as they settle (gcTime 0).
 */
import type { components } from "@coverage/api-types";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { CSRF_COOKIE, downloadFromApi, getJson, readCookie, sendJson } from "./client";
import { queryKeys } from "./query-keys";

type Schemas = components["schemas"];

export type MeOut = Schemas["MeOut"];
export type UserOut = Schemas["UserOut"];
export type UsageOut = Schemas["UsageOut"];
export type AccountOut = Schemas["AccountOut"];
export type SignOutOut = Schemas["SignOutOut"];
export type DeletionOut = Schemas["DeletionOut"];
export type RegisterIn = Schemas["RegisterIn"];
export type SignInIn = Schemas["SignInIn"];
export type PasswordChangeIn = Schemas["PasswordChangeIn"];
export type PasswordChangeOut = Schemas["PasswordChangeOut"];

/** Who is looking at the app; decides the account links in the sidebar. */
export type Viewer =
  { status: "loading" } | { status: "signed-out" } | { status: "signed-in"; isAdmin: boolean };

export const SIGNED_OUT_VIEWER: Viewer = { status: "signed-out" };
const SIGNED_OUT_ME: MeOut = { signed_in: false, user: null };

/** The current session: `signed_in: false` for visitors. Also sets the CSRF cookie when it is missing. */
export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: ({ signal }) => getJson<MeOut>("/api/me", signal),
    staleTime: 30_000,
  });
}

/** The viewer for the sidebar. While the session is unknown, neither Sign in nor Account shows. */
export function useViewer(): Viewer {
  const me = useMe();
  if (me.data === undefined) return me.isError ? SIGNED_OUT_VIEWER : { status: "loading" };
  const { user } = me.data;
  return me.data.signed_in && user !== null
    ? { status: "signed-in", isAdmin: user.is_admin }
    : SIGNED_OUT_VIEWER;
}

/** The signed-in user, or null for visitors and while loading. */
export function signedInUser(me: MeOut | undefined): UserOut | null {
  return me?.signed_in === true ? me.user : null;
}

export function useAccount(enabled = true) {
  return useQuery({
    queryKey: queryKeys.account.detail(),
    queryFn: ({ signal }) => getJson<AccountOut>("/api/account", signal),
    enabled,
  });
}

const MAX_NEXT_PATH = 512;

/** Any character below U+0021 (controls and the space), which the API refuses in `next`. */
function hasControlOrSpace(value: string): boolean {
  for (let index = 0; index < value.length; index += 1) {
    if (value.charCodeAt(index) < 0x21) return true;
  }
  return false;
}

/**
 * A same-site path to return to after sign-in: a path on this site outside
 * /api; anything else becomes `fallback` (`/` unless given).
 */
export function safeNextPath(value: string | null | undefined, fallback = "/"): string {
  if (
    value === null ||
    value === undefined ||
    value === "" ||
    value.length > MAX_NEXT_PATH ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.includes("\\") ||
    value.startsWith("/api") ||
    hasControlOrSpace(value)
  ) {
    return fallback;
  }
  return value;
}

/** Where a form goes after sign-in or registration when no `next` was given: Containers. */
export const AFTER_SIGN_IN_PATH = "/containers";

/** The web route of the sign-in page that returns to `next` afterwards. */
export function signInPagePath(next: string): string {
  return `/sign-in?${new URLSearchParams({ next: safeNextPath(next) }).toString()}`;
}

/** The web route of the registration page that returns to `next` afterwards. */
export function registerPagePath(next: string): string {
  return `/register?${new URLSearchParams({ next: safeNextPath(next) }).toString()}`;
}

/**
 * Forgets everything that belonged to the signed-out account. Public data (the
 * demonstration run set, reference data, shared run sets) stays cached.
 */
export function forgetAccount(client: QueryClient): void {
  client.setQueryData(queryKeys.me, SIGNED_OUT_ME);
  for (const root of ACCOUNT_ROOTS) client.removeQueries({ queryKey: root });
}

/** The query roots of data that belongs to one account. */
const ACCOUNT_ROOTS = [
  queryKeys.account.all,
  queryKeys.runSets.all,
  queryKeys.containers.all,
  queryKeys.mutations.all,
  queryKeys.runs.all,
  queryKeys.admin.all,
] as const;

/**
 * Register and sign-in have no session yet, so their CSRF check is the
 * double-submit cookie that GET /api/me sets. Asks for it when it is missing,
 * for example after a sign-out cleared it.
 */
export async function ensureCsrfCookie(client: QueryClient): Promise<void> {
  const token = readCookie(CSRF_COOKIE);
  if (token !== null && token !== "") return;
  const me = await getJson<MeOut>("/api/me");
  client.setQueryData(queryKeys.me, me);
}

/**
 * After a sign-in or registration: the new session, nothing cached from a
 * previous account, and every session query asked again.
 */
async function adoptSession(client: QueryClient, me: MeOut): Promise<void> {
  for (const root of ACCOUNT_ROOTS) client.removeQueries({ queryKey: root });
  client.setQueryData(queryKeys.me, me);
  await client.invalidateQueries({ queryKey: queryKeys.me });
}

/** POST /api/auth/register: creates the account and signs it in (201 MeOut). */
export function useRegister() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (body: RegisterIn) => {
      await ensureCsrfCookie(client);
      return sendJson<MeOut>("POST", "/api/auth/register", body);
    },
    onSuccess: (me) => adoptSession(client, me),
    gcTime: 0,
  });
}

/** POST /api/auth/login: signs in with a username and a password (200 MeOut). */
export function useSignIn() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (body: SignInIn) => {
      await ensureCsrfCookie(client);
      return sendJson<MeOut>("POST", "/api/auth/login", body);
    },
    onSuccess: (me) => adoptSession(client, me),
    gcTime: 0,
  });
}

/** POST /api/account/password: changes the password and ends every other session. */
export function useChangePassword() {
  return useMutation({
    mutationFn: (body: PasswordChangeIn) =>
      sendJson<PasswordChangeOut>("POST", "/api/account/password", body),
    gcTime: 0,
  });
}

export type SignOutScope = "this-session" | "everywhere";

export function useSignOut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (scope: SignOutScope) =>
      sendJson<SignOutOut>(
        "POST",
        scope === "everywhere" ? "/api/auth/logout-everywhere" : "/api/auth/logout",
      ),
    onSuccess: () => {
      forgetAccount(client);
    },
  });
}

export function useDeleteAccount() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => sendJson<DeletionOut>("DELETE", "/api/account"),
    onSuccess: () => {
      forgetAccount(client);
    },
  });
}

/** "Export my data": every row stored for this account, as one JSON file. */
export function exportAccountData(): Promise<string> {
  return downloadFromApi("/api/account/export", "coverage-lab-account.json");
}

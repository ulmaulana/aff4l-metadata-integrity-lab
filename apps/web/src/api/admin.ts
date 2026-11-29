/**
 * Admin (PRD F12): queue health, verifier adapter health with the OpenSSL
 * probe, accounts with quota use, suspension and deletion, and the audit log.
 * Every route answers 403 unless the signed-in account has the admin role.
 */
import type { components } from "@coverage/api-types";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys, withQuery } from "./query-keys";
import { type PageParams } from "./run-sets";
import { getJson, sendJson } from "./client";

type Schemas = components["schemas"];

export type QueueStatusOut = Schemas["QueueStatusOut"];
export type QueueCountOut = Schemas["QueueCountOut"];
export type FailedJobOut = Schemas["FailedJobOut"];
export type VerifierHealthOut = Schemas["VerifierHealthOut"];
export type AdapterHealthOut = Schemas["AdapterHealthOut"];
export type CapabilityTableOut = Schemas["CapabilityTableOut"];
export type OpenSSLHealthOut = Schemas["OpenSSLHealthOut"];
export type AdminUserOut = Schemas["AdminUserOut"];
export type AdminUserPage = Schemas["AdminUserPage"];
export type AuditEventOut = Schemas["AuditEventOut"];
export type AuditPage = Schemas["AuditPage"];
export type AuditAction = Schemas["AuditAction"];
export type DeletionOut = Schemas["DeletionOut"];
export type UserOut = Schemas["UserOut"];

/** How the audit log names each action; every API action has a label. */
export const AUDIT_ACTION_LABELS: Readonly<Record<AuditAction, string>> = {
  register: "Account created",
  sign_in: "Sign-in",
  sign_in_failed: "Failed sign-in",
  sign_out: "Sign-out",
  sign_out_everywhere: "Sign-out everywhere",
  upload: "Upload",
  build: "Build",
  mutation: "Mutation",
  run: "Run",
  rerun: "Re-run",
  manual_result: "Manual result",
  run_set: "Run set",
  share_create: "Share link created",
  share_revoke: "Share link revoked",
  export: "Export",
  account_export: "Account export",
  container_delete: "Container deleted",
  run_set_delete: "Run set deleted",
  account_delete: "Account deleted",
  password_change: "Password changed",
  password_reset: "Password reset by the operator",
  admin_grant: "Admin role granted",
  admin_revoke: "Admin role revoked",
  admin_suspend: "Account suspended by admin",
  admin_unsuspend: "Account unsuspended by admin",
  admin_delete: "Account data deleted by admin",
  purge: "Purge",
  import: "Manifest import",
  process: "Queue processed",
};

export const AUDIT_ACTIONS = Object.keys(AUDIT_ACTION_LABELS) as AuditAction[];

export function isAuditAction(value: string | null): value is AuditAction {
  return value !== null && Object.hasOwn(AUDIT_ACTION_LABELS, value);
}

/** Queue health refreshes every 30 s while the admin page is open. */
const QUEUE_REFRESH_MS = 30_000;

export function useQueueStatus(enabled = true) {
  return useQuery({
    queryKey: queryKeys.admin.queue(),
    queryFn: ({ signal }) => getJson<QueueStatusOut>("/api/admin/queue", signal),
    enabled,
    refetchInterval: QUEUE_REFRESH_MS,
  });
}

export function useVerifierHealth(enabled = true) {
  return useQuery({
    queryKey: queryKeys.admin.verifiers(),
    queryFn: ({ signal }) => getJson<VerifierHealthOut>("/api/admin/verifiers", signal),
    enabled,
  });
}

export function useAdminUsers(params: PageParams, enabled = true) {
  return useQuery({
    queryKey: queryKeys.admin.users({ ...params }),
    queryFn: ({ signal }) =>
      getJson<AdminUserPage>(withQuery("/api/admin/users", { ...params }), signal),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export interface AuditParams extends PageParams {
  action: AuditAction | null;
  actorId: number | null;
}

export function useAuditEvents(params: AuditParams, enabled = true) {
  const query = {
    action: params.action,
    actor_id: params.actorId,
    limit: params.limit,
    offset: params.offset,
  };
  return useQuery({
    queryKey: queryKeys.admin.audit(query),
    queryFn: ({ signal }) => getJson<AuditPage>(withQuery("/api/admin/audit", query), signal),
    enabled,
    placeholderData: keepPreviousData,
  });
}

const userPath = (id: number) => `/api/admin/users/${String(id)}`;

export function useSetSuspended() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, suspended }: { userId: number; suspended: boolean }) =>
      sendJson<UserOut>("POST", `${userPath(userId)}/${suspended ? "suspend" : "unsuspend"}`),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.admin.userLists() });
      void client.invalidateQueries({ queryKey: queryKeys.admin.auditLists() });
    },
  });
}

export function useDeleteUserData() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (userId: number) => sendJson<DeletionOut>("DELETE", userPath(userId)),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.admin.userLists() });
      void client.invalidateQueries({ queryKey: queryKeys.admin.auditLists() });
    },
  });
}

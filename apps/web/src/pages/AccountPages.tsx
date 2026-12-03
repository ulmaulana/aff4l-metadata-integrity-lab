import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys, useMe } from "../api/queries";
import type {
  AdapterHealthOut,
  AdminUserOut,
  AuditEventOut,
  FailedJobOut,
  QueueCountOut,
} from "../api/types";
import {
  ChangePasswordForm,
  RegisterForm,
  SignInForm,
} from "../components/account/CredentialForms";
import { Page, PageSection } from "../components/page/Page";
import {
  QueryError,
  errorDetail,
  isForbidden,
  isUnauthorized,
} from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { DisplayNumeral, DisplayRow } from "../components/ui/DisplayRow";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { InputField } from "../components/ui/InputField";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { SelectField } from "../components/ui/SelectField";
import { StatusMark } from "../components/ui/StatusMark";
import { EmptyState, LoadingState } from "../components/ui/states";
import { safeNextPath } from "../lib/credentials";
import { formatSize } from "../lib/format";
import { formatTimestamp } from "../lib/time";

/** Account of the signed-in user (PRD F1). */
export function AccountPage() {
  const queryClient = useQueryClient();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const account = useQuery({
    queryKey: queryKeys.account,
    queryFn: ({ signal }) => api.getAccount(signal),
    retry: false,
  });

  const signOut = useMutation({
    mutationFn: api.signOut,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.me });
      void queryClient.invalidateQueries({ queryKey: queryKeys.account });
      setStatusMessage("Signed out of this browser.");
    },
  });

  const signOutAll = useMutation({
    mutationFn: api.signOutEverywhere,
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.me });
      void queryClient.invalidateQueries({ queryKey: queryKeys.account });
      setStatusMessage(`Signed out everywhere (${String(result.sessions_ended)} sessions ended).`);
    },
  });

  const exportData = useMutation({
    mutationFn: api.exportAccountData,
    onSuccess: (exported) => {
      api.downloadJsonFile(exported, "coverage-lab-account.json");
      setStatusMessage("Downloaded your account data export.");
    },
    onError: (error) => {
      setStatusMessage(errorDetail(error));
    },
  });

  const deleteAccount = useMutation({
    mutationFn: api.deleteAccount,
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.me });
      void queryClient.invalidateQueries({ queryKey: queryKeys.account });
      setStatusMessage(result.message);
    },
    onError: (error) => {
      setStatusMessage(errorDetail(error));
    },
  });

  const signedOut = account.isError && isUnauthorized(account.error);
  const data = account.data?.user !== undefined ? account.data : undefined;

  return (
    <Page title="Account" description="Usage against your quota, your data and your sessions.">
      {statusMessage === null ? null : (
        <p role="status" className="type-body-md text-primary">
          {statusMessage}
        </p>
      )}

      <PageSection title="Usage">
        {account.isPending ? (
          <LoadingState label="Loading account usage." />
        ) : signedOut || data === undefined ? (
          <EmptyState
            title="No usage to show."
            description="Storage, runs per day and queued jobs appear here against your quota: 200 MB of storage, 200 runs per day and 20 queued jobs at once."
          />
        ) : (
          <div className="flex flex-col">
            <DisplayRow
              label={`Signed in as ${data.user.provider}${data.user.is_admin ? " · admin" : ""}`}
              name={data.user.display_name}
              value={
                <span className="type-code-sm text-secondary">
                  {data.user.username ?? data.user.email ?? "—"}
                </span>
              }
            />
            <EngravedDivider />
            <DisplayRow
              label="Storage used"
              name={`Limit ${formatSize(data.usage.storage_bytes_limit)}`}
              value={<DisplayNumeral>{formatSize(data.usage.storage_bytes)}</DisplayNumeral>}
            />
            <EngravedDivider />
            <DisplayRow
              label="Runs started today (UTC)"
              name={`Limit ${String(data.usage.runs_per_day_limit)} per day`}
              value={<DisplayNumeral>{data.usage.runs_today}</DisplayNumeral>}
              unit="runs"
            />
            <EngravedDivider />
            <DisplayRow
              label="Queued jobs"
              name={`Limit ${String(data.usage.queued_jobs_limit)} at once · ${String(data.usage.pending_runs)} pending`}
              value={<DisplayNumeral>{data.usage.queued_jobs}</DisplayNumeral>}
              unit="queued"
            />
            <EngravedDivider />
            <div className="flex flex-wrap gap-sm pt-md">
              <Button
                variant="secondary"
                disabled={signOut.isPending}
                onClick={() => {
                  signOut.mutate();
                }}
              >
                Sign out
              </Button>
              <Button
                variant="secondary"
                disabled={signOutAll.isPending}
                onClick={() => {
                  signOutAll.mutate();
                }}
              >
                Sign out everywhere
              </Button>
            </div>
          </div>
        )}
      </PageSection>

      <PageSection title="Export my data">
        {data === undefined ? (
          <EmptyState
            title="No export yet."
            description="An export of your containers, mutations and runs appears here when you request one."
          />
        ) : (
          <div className="flex flex-col items-start gap-md">
            <p className="type-body-md text-secondary">
              Download every row stored for this account as JSON.
            </p>
            <Button
              variant="secondary"
              disabled={exportData.isPending}
              onClick={() => {
                exportData.mutate();
              }}
            >
              {exportData.isPending ? "Preparing export" : "Export my data"}
            </Button>
          </div>
        )}
      </PageSection>

      {data?.user.username !== undefined && data.user.username !== null ? (
        <PageSection title="Change password">
          <ChangePasswordForm username={data.user.username} />
        </PageSection>
      ) : null}

      <PageSection title="Delete account">
        <p className="type-body-md text-secondary">
          Deleting your account removes your rows and files within 24 hours.
        </p>
        {data === undefined ? null : (
          <div className="flex flex-col items-start gap-md pt-sm">
            <label className="inline-flex items-center gap-sm type-body-sm text-primary">
              <input
                type="checkbox"
                checked={confirmDelete}
                onChange={(event) => {
                  setConfirmDelete(event.currentTarget.checked);
                }}
              />
              I understand all my containers, mutations, runs and share links will be deleted.
            </label>
            <Button
              variant="secondary"
              disabled={!confirmDelete || deleteAccount.isPending}
              onClick={() => {
                deleteAccount.mutate();
              }}
            >
              Delete account
            </Button>
          </div>
        )}
      </PageSection>
    </Page>
  );
}

type AuthMode = "sign-in" | "register";

const AUTH_PATHS: Readonly<Record<AuthMode, string>> = {
  "sign-in": "/sign-in",
  register: "/register",
};

const authOptions = [
  { value: "sign-in", label: "Sign in" },
  { value: "register", label: "Create account" },
] as const satisfies readonly { value: AuthMode; label: string }[];

/** Combined local account panel (sign in / create account), plus optional OAuth providers. */
function AuthPage({ mode }: { mode: AuthMode }) {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const next = safeNextPath(searchParams.get("next"));
  const signingIn = mode === "sign-in";

  const me = useMe();
  const signedInUser = me.data?.signed_in === true ? me.data.user : null;

  const providers = useQuery({
    queryKey: queryKeys.providers,
    queryFn: ({ signal }) => api.listSignInProviders(signal),
    retry: false,
  });

  const oauthList = providers.data?.providers ?? [];

  return (
    <Page
      title={signingIn ? "Sign in" : "Create account"}
      description="An account holds your own containers, mutations and runs. Local accounts store your username, display name and an Argon2id password hash; no email address is required."
    >
      {me.isPending ? (
        <LoadingState label="Checking your session." />
      ) : signedInUser !== null ? (
        <EmptyState
          title={`You are signed in as ${signedInUser.display_name}.`}
          description="Your containers, run sets and account are one click away."
          action={
            <div className="flex flex-wrap gap-sm">
              <Button asChild variant="secondary">
                <Link to={next}>Continue</Link>
              </Button>
              <Button asChild variant="secondary">
                <Link to="/account">Open account</Link>
              </Button>
            </div>
          }
        />
      ) : (
        <div className="flex flex-col items-start gap-lg">
          <div className="flex flex-col items-start gap-md">
            <section
              aria-label="Sign in or create an account"
              className="flex w-full max-w-136 flex-col gap-lg rounded-none bg-on-primary p-lg"
            >
              <SegmentedControl
                label="Sign in or create an account"
                options={authOptions}
                value={mode}
                onValueChange={(value) => {
                  void navigate({ pathname: AUTH_PATHS[value], search: location.search });
                }}
                className="border border-graphite"
              />
              {signingIn ? <SignInForm next={next} /> : <RegisterForm next={next} />}
            </section>
            <p className="max-w-[72ch] type-body-sm text-secondary">
              There is no password reset by email: if you forget your password, the project owner
              resets it for you.
            </p>
          </div>

          {oauthList.length > 0 ? (
            <section aria-label="OAuth providers" className="flex flex-col items-start gap-sm">
              <p className="type-label-md text-secondary">Or continue with a configured provider</p>
              <div className="flex flex-wrap gap-md">
                {oauthList.map((provider) => (
                  <Button key={provider.provider} asChild variant="secondary">
                    <a href={`${provider.login_path}?next=${encodeURIComponent(next)}`}>
                      Sign in with {provider.display_name}
                    </a>
                  </Button>
                ))}
              </div>
            </section>
          ) : null}
        </div>
      )}
    </Page>
  );
}

/** /sign-in: the auth panel on its Sign in segment. */
export function SignInPage() {
  return <AuthPage mode="sign-in" />;
}

/** /register: the auth panel on its Create account segment. */
export function RegisterPage() {
  return <AuthPage mode="register" />;
}

const queueHelper = dataTableColumnHelper<QueueCountOut>();
const failedJobHelper = dataTableColumnHelper<FailedJobOut>();
const adapterHelper = dataTableColumnHelper<AdapterHealthOut>();
const adminUserHelper = dataTableColumnHelper<AdminUserOut>();
const auditHelper = dataTableColumnHelper<AuditEventOut>();

/** Project owner view (PRD F12). */
export function AdminPage() {
  const queryClient = useQueryClient();
  const [auditAction, setAuditAction] = useState("");
  const [adminMessage, setAdminMessage] = useState<string | null>(null);

  const queue = useQuery({
    queryKey: queryKeys.adminQueue,
    queryFn: ({ signal }) => api.getQueueStatus(signal),
    retry: false,
  });

  const verifiers = useQuery({
    queryKey: queryKeys.adminVerifiers,
    queryFn: ({ signal }) => api.getVerifierHealth(signal),
    retry: false,
  });

  const users = useQuery({
    queryKey: queryKeys.adminUsers,
    queryFn: ({ signal }) => api.listAdminUsers({ limit: 100 }, signal),
    retry: false,
  });

  const audit = useQuery({
    queryKey: queryKeys.adminAudit(auditAction),
    queryFn: ({ signal }) =>
      api.listAuditEvents(
        auditAction === "" ? { limit: 100 } : { action: auditAction, limit: 100 },
        signal,
      ),
    retry: false,
  });

  const demoPlan = useQuery({
    queryKey: queryKeys.adminDemoImportPlan,
    queryFn: ({ signal }) => api.getDemoImportPlan(signal),
    retry: false,
  });

  const suspend = useMutation({
    mutationFn: api.suspendUser,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.adminUsers });
      void queryClient.invalidateQueries({ queryKey: ["admin", "audit"] });
    },
  });

  const unsuspend = useMutation({
    mutationFn: api.unsuspendUser,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.adminUsers });
      void queryClient.invalidateQueries({ queryKey: ["admin", "audit"] });
    },
  });

  const removeUser = useMutation({
    mutationFn: api.deleteUserData,
    onSuccess: (result) => {
      setAdminMessage(result.message);
      void queryClient.invalidateQueries({ queryKey: queryKeys.adminUsers });
      void queryClient.invalidateQueries({ queryKey: ["admin", "audit"] });
    },
  });

  const importDemo = useMutation({
    mutationFn: async (file: File) => {
      const parsed: unknown = JSON.parse(await file.text());
      const manifests = Array.isArray(parsed)
        ? (parsed as Record<string, unknown>[])
        : typeof parsed === "object" &&
            parsed !== null &&
            "runs" in parsed &&
            Array.isArray(parsed.runs)
          ? (parsed.runs as Record<string, unknown>[]).map((entry) => {
              const inner = entry.manifest;
              return typeof inner === "object" && inner !== null
                ? (inner as Record<string, unknown>)
                : entry;
            })
          : null;
      if (manifests === null || manifests.length === 0) {
        throw new Error("The JSON file must contain an array of run manifests.");
      }
      return api.importDemoManifests(manifests);
    },
    onSuccess: (result) => {
      setAdminMessage(`Imported ${String(result.imported.length)} demonstration runs.`);
      void queryClient.invalidateQueries({ queryKey: queryKeys.adminDemoImportPlan });
      void queryClient.invalidateQueries({ queryKey: queryKeys.demoRunSet });
    },
    onError: (error) => {
      setAdminMessage(errorDetail(error));
    },
  });

  const queueColumns = queueHelper.columns([
    queueHelper.accessor("queue", { header: "Queue", meta: { mono: true } }),
    queueHelper.accessor("status", { header: "Status" }),
    queueHelper.accessor("count", { header: "Jobs", meta: { align: "end" } }),
  ]);

  const failureColumns = failedJobHelper.columns([
    failedJobHelper.accessor("job_id", { header: "Job", meta: { mono: true } }),
    failedJobHelper.accessor("queue", { header: "Queue", meta: { mono: true } }),
    failedJobHelper.accessor("run_id", {
      header: "Run",
      meta: { mono: true },
      cell: (info) => (info.getValue() === null ? "—" : String(info.getValue())),
    }),
    failedJobHelper.accessor("attempts", { header: "Attempts", meta: { align: "end" } }),
    failedJobHelper.accessor("failed_at", {
      header: "Failed at",
      meta: { mono: true },
      cell: (info) => {
        const value = info.getValue();
        return value === null ? "—" : formatTimestamp(value);
      },
    }),
  ]);

  const adapterColumns = adapterHelper.columns([
    adapterHelper.accessor("display_name", { header: "Verifier" }),
    adapterHelper.accessor("version", { header: "Version", meta: { mono: true } }),
    adapterHelper.accessor("mode", { header: "Mode" }),
    adapterHelper.accessor("runs_in_service", {
      header: "Execution",
      cell: (info) => (info.getValue() ? "In service" : "External / manual"),
    }),
    adapterHelper.accessor("healthy", {
      header: "Health",
      cell: (info) => <StatusMark baseline={info.getValue() ? "valid" : "invalid"} size="sm" />,
    }),
    adapterHelper.accessor("capability_confirmed", {
      header: "Capabilities",
      cell: (info) => (info.getValue() ? "Confirmed" : "Unconfirmed"),
    }),
    adapterHelper.accessor("detail", { header: "Detail" }),
  ]);

  const userColumns = adminUserHelper.columns([
    adminUserHelper.display({
      id: "name",
      header: "Account",
      cell: (info) => `${info.row.original.user.display_name} (${info.row.original.user.provider})`,
    }),
    adminUserHelper.display({
      id: "storage",
      header: "Storage",
      meta: { align: "end" },
      cell: (info) => formatSize(info.row.original.usage.storage_bytes),
    }),
    adminUserHelper.display({
      id: "runs",
      header: "Runs today",
      meta: { align: "end" },
      cell: (info) => String(info.row.original.usage.runs_today),
    }),
    adminUserHelper.display({
      id: "state",
      header: "Status",
      cell: (info) =>
        info.row.original.deletion_pending
          ? "Deletion pending"
          : info.row.original.user.suspended
            ? "Suspended"
            : info.row.original.user.is_admin
              ? "Admin"
              : "Active",
    }),
    adminUserHelper.display({
      id: "actions",
      header: "Actions",
      meta: { align: "end" },
      cell: (info) => {
        const { user, deletion_pending } = info.row.original;
        if (user.is_admin || deletion_pending) return "—";
        return (
          <div className="inline-flex flex-wrap justify-end gap-xs">
            {user.suspended ? (
              <Button
                variant="secondary"
                disabled={unsuspend.isPending}
                onClick={() => {
                  unsuspend.mutate(user.id);
                }}
              >
                Unsuspend
              </Button>
            ) : (
              <Button
                variant="secondary"
                disabled={suspend.isPending}
                onClick={() => {
                  suspend.mutate(user.id);
                }}
              >
                Suspend
              </Button>
            )}
            <Button
              variant="secondary"
              disabled={removeUser.isPending}
              onClick={() => {
                removeUser.mutate(user.id);
              }}
            >
              Delete
            </Button>
          </div>
        );
      },
    }),
  ]);

  const auditColumns = auditHelper.columns([
    auditHelper.accessor("created_at", {
      header: "Time",
      meta: { mono: true },
      cell: (info) => formatTimestamp(info.getValue()),
    }),
    auditHelper.accessor("action", { header: "Action", meta: { mono: true } }),
    auditHelper.accessor("actor_id", {
      header: "Actor",
      meta: { mono: true },
      cell: (info) => (info.getValue() === null ? "system" : String(info.getValue())),
    }),
    auditHelper.display({
      id: "target",
      header: "Target",
      meta: { mono: true },
      cell: (info) =>
        info.row.original.target_type === null
          ? "—"
          : `${info.row.original.target_type}:${info.row.original.target_id ?? ""}`,
    }),
    auditHelper.display({
      id: "details",
      header: "Details",
      meta: { mono: true },
      cell: (info) => JSON.stringify(info.row.original.details),
    }),
  ]);

  const noAdminAccess = queue.isError && (isUnauthorized(queue.error) || isForbidden(queue.error));

  return (
    <Page
      title="Admin"
      description="Queue health, verifier adapter health, users, quotas and the audit log."
    >
      {adminMessage === null ? null : (
        <p role="status" className="type-body-md text-primary">
          {adminMessage}
        </p>
      )}

      {noAdminAccess ? null : queue.isError ? (
        <QueryError
          step="Loading admin view"
          error={queue.error}
          onRetry={() => {
            void queue.refetch();
          }}
        />
      ) : null}

      <PageSection title="Queue">
        {queue.isPending ? (
          <LoadingState label="Loading queue status." />
        ) : queue.data?.run_statuses === undefined ? (
          <EmptyState
            title="No queue data to show."
            description="Queue depth and failed jobs appear here."
          />
        ) : (
          <div className="flex flex-col gap-md">
            <DisplayRow
              label="Run statuses"
              name={
                Object.entries(queue.data.run_statuses)
                  .map(([status, count]) => `${status.replaceAll("_", " ")}: ${String(count)}`)
                  .join(" · ") || "No runs recorded"
              }
              value={<DisplayNumeral>{queue.data.failures.length}</DisplayNumeral>}
              unit="failed"
            />
            {queue.data.jobs.length > 0 ? (
              <DataTable
                caption="Queue job counts"
                columns={queueColumns}
                data={queue.data.jobs}
                getRowId={(row) => `${row.queue}-${row.status}`}
              />
            ) : null}
            {queue.data.failures.length > 0 ? (
              <DataTable
                caption="Failed queue jobs"
                columns={failureColumns}
                data={queue.data.failures}
                getRowId={(row) => String(row.job_id)}
              />
            ) : null}
          </div>
        )}
      </PageSection>

      <PageSection title="Verifier adapters">
        {verifiers.isPending ? (
          <LoadingState label="Checking verifier adapters." />
        ) : verifiers.data?.openssl === undefined ? (
          <EmptyState
            title="No adapter status to show."
            description="The health of each verifier adapter appears here."
          />
        ) : (
          <div className="flex flex-col gap-md">
            <DisplayRow
              label="OpenSSL command line"
              name={verifiers.data.openssl.detail}
              value={
                <StatusMark baseline={verifiers.data.openssl.available ? "valid" : "invalid"} />
              }
            />
            <DataTable
              caption="Registered verifier adapters"
              columns={adapterColumns}
              data={verifiers.data.adapters}
              getRowId={(row) => row.key}
            />
            <div className="flex flex-wrap items-end gap-md pt-sm">
              {demoPlan.data !== undefined && demoPlan.data.items.length > 0 ? (
                <Button
                  variant="secondary"
                  onClick={() => {
                    api.downloadJsonFile(demoPlan.data, "demo-import-plan.json");
                  }}
                >
                  Download demo import plan ({String(demoPlan.data.items.length)})
                </Button>
              ) : null}
              <InputField
                label="Import demonstration manifests JSON"
                type="file"
                accept=".json,application/json"
                disabled={importDemo.isPending}
                onChange={(event) => {
                  const selected = event.currentTarget.files?.[0];
                  if (selected !== undefined) importDemo.mutate(selected);
                }}
              />
            </div>
          </div>
        )}
      </PageSection>

      <PageSection title="Users">
        {users.isPending ? (
          <LoadingState label="Loading users." />
        ) : users.data === undefined || users.data.items.length === 0 ? (
          <EmptyState
            title="No users to show."
            description="Each account appears here with its quota use and the actions to suspend it or delete its data."
          />
        ) : (
          <DataTable
            caption={`Accounts (${String(users.data.total)})`}
            columns={userColumns}
            data={users.data.items}
            getRowId={(row) => String(row.user.id)}
          />
        )}
      </PageSection>

      <PageSection title="Audit log">
        {audit.data === undefined ? (
          <EmptyState
            title="No audit events to show."
            description="Sign-in, upload, run, share, export and delete events appear here."
          />
        ) : (
          <div className="flex flex-col gap-md">
            <SelectField
              label="Filter by action"
              value={auditAction}
              className="max-w-64"
              onChange={(event) => {
                setAuditAction(event.currentTarget.value);
              }}
            >
              <option value="">All actions</option>
              <option value="sign_in">sign_in</option>
              <option value="upload">upload</option>
              <option value="build">build</option>
              <option value="mutation">mutation</option>
              <option value="run">run</option>
              <option value="run_set">run_set</option>
              <option value="import">import</option>
              <option value="export">export</option>
              <option value="share_create">share_create</option>
              <option value="account_delete">account_delete</option>
              <option value="admin_suspend">admin_suspend</option>
              <option value="admin_delete">admin_delete</option>
            </SelectField>
            <DataTable
              caption={`Audit events (${String(audit.data.total)})`}
              columns={auditColumns}
              data={audit.data.items}
              getRowId={(row) => String(row.id)}
            />
          </div>
        )}
      </PageSection>
    </Page>
  );
}

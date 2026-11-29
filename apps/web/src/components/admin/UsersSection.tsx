import { useState } from "react";
import {
  useAdminUsers,
  useDeleteUserData,
  useSetSuspended,
  type AdminUserOut,
} from "../../api/admin";
import { formatSize, padCount } from "../../lib/format";
import { formatTimestamp } from "../../lib/time";
import { ConfirmAction } from "../account/ConfirmAction";
import { Button } from "../ui/Button";
import { ErrorState, LoadingState } from "../ui/states";
import { Pager } from "./Pager";
import { describeApiError } from "../../api/client";

const PAGE_SIZE = 50;

function UserRow({ item }: { item: AdminUserOut }) {
  const { user, usage } = item;
  const suspend = useSetSuspended();
  const remove = useDeleteUserData();
  const [message, setMessage] = useState<string | null>(null);
  const manageable = !user.is_admin && !item.deletion_pending;
  const states = [
    user.is_admin ? "Admin" : null,
    user.suspended ? "Suspended" : null,
    item.deletion_pending ? "Deletion pending" : null,
  ].filter((value) => value !== null);

  return (
    <li className="flex flex-col gap-sm border-t border-b border-t-hairline-light border-b-hairline-dark py-md">
      <div className="flex flex-col gap-xs">
        <span className="type-headline-md break-words text-primary">{user.display_name}</span>
        <span className="type-body-sm text-secondary">
          Account {user.id} · <span className="type-code-sm text-primary">{user.username}</span> ·{" "}
          {item.password_set ? "Password set" : "No password set"} · since{" "}
          <span className="type-code-sm">{formatTimestamp(user.created_at)}</span>
        </span>
        {states.length === 0 ? null : (
          <span className="type-label-md text-primary">{states.join(" · ")}</span>
        )}
        <span className="type-body-sm text-primary tabular-nums">
          Storage {formatSize(usage.storage_bytes)} of {formatSize(usage.storage_bytes_limit)} ·
          Runs today {padCount(usage.runs_today)} of {usage.runs_per_day_limit} · Queued{" "}
          {padCount(usage.queued_jobs)} of {usage.queued_jobs_limit}
        </span>
      </div>
      {manageable ? (
        <div className="flex flex-col items-start gap-sm">
          <Button
            aria-label={`${user.suspended ? "Unsuspend account" : "Suspend account"} of ${user.display_name}`}
            disabled={suspend.isPending}
            onClick={() => {
              setMessage(null);
              suspend.mutate(
                { userId: user.id, suspended: !user.suspended },
                {
                  onSuccess: (updated) => {
                    setMessage(
                      updated.suspended
                        ? "Account suspended: it can no longer use the API and its share links stop working."
                        : "Account unsuspended.",
                    );
                  },
                },
              );
            }}
          >
            {user.suspended ? "Unsuspend account" : "Suspend account"}
          </Button>
          {suspend.isError ? (
            <p role="alert" className="type-body-sm text-primary">
              {user.suspended ? "Unsuspending" : "Suspending"} the account failed.{" "}
              {describeApiError(suspend.error)}
            </p>
          ) : null}
          <ConfirmAction
            label="Delete account data"
            context={`of ${user.display_name}`}
            question={`Delete every row and file of ${user.display_name}?`}
            description="The account is marked for deletion now; maintenance removes its containers, mutations, runs, run sets and share links within 24 hours. This cannot be undone."
            cancelLabel="Keep account data"
            pending={remove.isPending}
            pendingText="Scheduling the deletion."
            error={remove.isError ? describeApiError(remove.error) : null}
            onConfirm={() => {
              remove.mutate(user.id, {
                onSuccess: (out) => {
                  setMessage(out.message);
                },
              });
            }}
          />
        </div>
      ) : null}
      <p role="status" className="type-body-sm text-primary">
        {message}
      </p>
    </li>
  );
}

/** Accounts with their quota use, with suspension and deletion (PRD F12). */
export function UsersSection() {
  const [offset, setOffset] = useState(0);
  const users = useAdminUsers({ limit: PAGE_SIZE, offset });
  if (users.isPending) return <LoadingState label="Loading the accounts." />;
  if (users.isError) {
    return (
      <ErrorState
        step="Loading the accounts"
        detail={describeApiError(users.error)}
        retryLabel="Reload accounts"
        onRetry={() => {
          void users.refetch();
        }}
      />
    );
  }
  return (
    <div className="flex flex-col gap-md">
      <p className="type-body-sm text-secondary">
        Admin accounts are set from the command line (manage set-admin) and cannot be suspended or
        deleted here. An account without a password cannot sign in until the operator sets one.
      </p>
      {users.data.items.length === 0 ? (
        <p className="type-body-md text-secondary">No accounts yet.</p>
      ) : (
        <ul aria-label="Accounts" className="flex flex-col">
          {users.data.items.map((item) => (
            <UserRow key={item.user.id} item={item} />
          ))}
        </ul>
      )}
      <Pager
        noun="Accounts"
        total={users.data.total}
        offset={offset}
        limit={PAGE_SIZE}
        pending={users.isFetching}
        onOffsetChange={setOffset}
      />
    </div>
  );
}

import { useState, type SubmitEvent } from "react";
import {
  AUDIT_ACTIONS,
  AUDIT_ACTION_LABELS,
  isAuditAction,
  useAuditEvents,
  type AuditAction,
  type AuditEventOut,
} from "../../api/admin";
import { formatTimestamp } from "../../lib/time";
import { parseId } from "../run-sets/profile";
import { Button } from "../ui/Button";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { InputField } from "../ui/InputField";
import { SelectField } from "../ui/SelectField";
import { ErrorState, LoadingState } from "../ui/states";
import { Pager } from "./Pager";
import { describeApiError } from "../../api/client";

const PAGE_SIZE = 50;

const ACTION_OPTIONS = [
  { value: "", label: "Every action" },
  ...AUDIT_ACTIONS.map((action) => ({ value: action, label: AUDIT_ACTION_LABELS[action] })),
];

function actionLabel(action: string): string {
  return isAuditAction(action) ? AUDIT_ACTION_LABELS[action] : action;
}

/** The actor's username with its account id; a deleted account keeps only its id. */
export function actorLabel(event: AuditEventOut): string {
  if (event.actor_id === null) return "None";
  const id = `account ${String(event.actor_id)}`;
  return event.actor_username === null
    ? `Account ${String(event.actor_id)}`
    : `${event.actor_username} (${id})`;
}

const column = dataTableColumnHelper<AuditEventOut>();
const auditColumns = column.columns([
  column.accessor((event) => formatTimestamp(event.created_at), {
    id: "time",
    header: "Time",
    meta: { mono: true },
  }),
  column.accessor((event) => actionLabel(event.action), { id: "action", header: "Action" }),
  column.accessor(actorLabel, { id: "actor", header: "Actor" }),
  column.accessor(
    (event) =>
      event.target_type === null ? "None" : `${event.target_type} ${event.target_id ?? ""}`.trim(),
    { id: "target", header: "Target", meta: { mono: true } },
  ),
  column.accessor(
    (event) => (Object.keys(event.details).length === 0 ? "" : JSON.stringify(event.details)),
    { id: "details", header: "Details", meta: { mono: true } },
  ),
]);

interface Filters {
  action: AuditAction | null;
  actorId: number | null;
}

/** The audit log (PRD section 8): newest first, 50 per page, filtered by action or actor. */
export function AuditLogSection() {
  const [filters, setFilters] = useState<Filters>({ action: null, actorId: null });
  const [draftAction, setDraftAction] = useState("");
  const [draftActor, setDraftActor] = useState("");
  const [actorError, setActorError] = useState<string | undefined>(undefined);
  const [offset, setOffset] = useState(0);
  const events = useAuditEvents({ ...filters, limit: PAGE_SIZE, offset });

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const actorId = draftActor.trim() === "" ? null : parseId(draftActor.trim());
    if (draftActor.trim() !== "" && actorId === null) {
      setActorError("An account id is a whole number above zero.");
      return;
    }
    setActorError(undefined);
    setOffset(0);
    setFilters({ action: isAuditAction(draftAction) ? draftAction : null, actorId });
  };

  return (
    <div className="flex flex-col gap-md">
      <form
        noValidate
        onSubmit={onSubmit}
        aria-label="Filter the audit log"
        className="flex flex-wrap items-end gap-md"
      >
        <SelectField
          label="Action"
          value={draftAction}
          className="w-full max-w-72"
          options={ACTION_OPTIONS}
          onChange={(event) => {
            setDraftAction(event.currentTarget.value);
          }}
        />
        <InputField
          label="Actor account id"
          inputMode="numeric"
          value={draftActor}
          className="w-full max-w-48"
          {...(actorError === undefined ? {} : { error: actorError })}
          onChange={(event) => {
            setDraftActor(event.currentTarget.value);
          }}
        />
        <Button type="submit">Filter events</Button>
      </form>
      {events.isPending ? <LoadingState label="Loading the audit log." /> : null}
      {events.isError ? (
        <ErrorState
          step="Loading the audit log"
          detail={describeApiError(events.error)}
          retryLabel="Reload audit log"
          onRetry={() => {
            void events.refetch();
          }}
        />
      ) : null}
      {events.data === undefined ? null : (
        <>
          {events.data.items.length === 0 ? (
            <p className="type-body-md text-secondary">No audit events match these filters.</p>
          ) : (
            <DataTable
              caption="Audit events, newest first"
              columns={auditColumns}
              data={events.data.items}
              getRowId={(event) => String(event.id)}
            />
          )}
          <Pager
            noun="Events"
            total={events.data.total}
            offset={offset}
            limit={PAGE_SIZE}
            pending={events.isFetching}
            onOffsetChange={setOffset}
          />
        </>
      )}
    </div>
  );
}

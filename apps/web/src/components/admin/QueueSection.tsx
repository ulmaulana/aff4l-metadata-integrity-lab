import { useQueueStatus, type FailedJobOut, type QueueCountOut } from "../../api/admin";
import { RUN_STATUSES, RUN_STATUS_LABELS } from "../../api/run-sets";
import { padCount } from "../../lib/format";
import { formatTimestamp } from "../../lib/time";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { DisplayNumeral, DisplayRow } from "../ui/DisplayRow";
import { EngravedDivider } from "../ui/EngravedDivider";
import { ErrorState, LoadingState } from "../ui/states";
import { describeApiError } from "../../api/client";

const jobColumn = dataTableColumnHelper<QueueCountOut>();
const jobColumns = jobColumn.columns([
  jobColumn.accessor("queue", { header: "Queue", meta: { mono: true } }),
  jobColumn.accessor("status", { header: "Status", meta: { mono: true } }),
  jobColumn.accessor("count", { header: "Jobs", meta: { align: "end" } }),
]);

const failureColumn = dataTableColumnHelper<FailedJobOut>();
const failureColumns = failureColumn.columns([
  failureColumn.accessor("job_id", { header: "Job", meta: { align: "end" } }),
  failureColumn.accessor("queue", { header: "Queue", meta: { mono: true } }),
  failureColumn.accessor("task_name", { header: "Task", meta: { mono: true } }),
  failureColumn.accessor((job) => (job.run_id === null ? "None" : String(job.run_id)), {
    id: "run",
    header: "Run",
    meta: { align: "end" },
  }),
  failureColumn.accessor("attempts", { header: "Attempts", meta: { align: "end" } }),
  failureColumn.accessor(
    (job) => (job.failed_at === null ? "Not recorded" : formatTimestamp(job.failed_at)),
    { id: "failed", header: "Failed at", meta: { mono: true } },
  ),
]);

/** Queue depth and failures (PRD F12), refreshed every 30 s. */
export function QueueSection() {
  const queue = useQueueStatus();
  if (queue.isPending) return <LoadingState label="Loading the queue status." />;
  if (queue.isError) {
    return (
      <ErrorState
        step="Loading the queue status"
        detail={describeApiError(queue.error)}
        retryLabel="Reload queue status"
        onRetry={() => {
          void queue.refetch();
        }}
      />
    );
  }
  const status = queue.data;
  const count = (key: (typeof RUN_STATUSES)[number]) => status.run_statuses[key] ?? 0;

  return (
    <div className="flex flex-col gap-md">
      <div className="flex flex-col">
        <DisplayRow
          label={
            status.oldest_waiting_at === null
              ? "Nothing waits in the queue"
              : `Oldest waiting since ${formatTimestamp(status.oldest_waiting_at)}`
          }
          name="Queued runs"
          value={<DisplayNumeral>{padCount(count("queued"))}</DisplayNumeral>}
          unit="runs"
        />
        <EngravedDivider />
        <DisplayRow
          label="At most 5 runs execute at once across all users"
          name="Running"
          value={<DisplayNumeral>{padCount(count("running"))}</DisplayNumeral>}
          unit="runs"
        />
        <EngravedDivider />
        <DisplayRow
          label="Jobs that ended in failure, newest first"
          name="Failed jobs"
          value={<DisplayNumeral>{padCount(status.failures.length)}</DisplayNumeral>}
          unit="jobs"
        />
      </div>
      <p className="type-body-sm text-secondary tabular-nums">
        Runs by status:{" "}
        {RUN_STATUSES.map((key) => `${RUN_STATUS_LABELS[key]} ${String(count(key))}`).join(" · ")}.
        Workers seen: {status.live_workers}. Batches run inside the api, triggered every minute and
        by open run set pages.
      </p>
      {status.jobs.length === 0 ? (
        <p className="type-body-md text-secondary">No jobs in the queue tables.</p>
      ) : (
        <DataTable
          caption="Jobs by queue and status"
          columns={jobColumns}
          data={status.jobs}
          getRowId={(job) => `${job.queue}:${job.status}`}
        />
      )}
      {status.failures.length === 0 ? (
        <p className="type-body-md text-secondary">No failed jobs.</p>
      ) : (
        <DataTable
          caption="Failed jobs"
          columns={failureColumns}
          data={status.failures}
          getRowId={(job) => String(job.job_id)}
        />
      )}
    </div>
  );
}

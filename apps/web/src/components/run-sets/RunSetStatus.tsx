import {
  RUN_STATUSES,
  RUN_STATUS_LABELS,
  activeRunCount,
  statusCount,
  type ProcessingState,
  type RunSetOut,
} from "../../api/run-sets";
import { formatDuration } from "../../lib/format";

/** "12 finished · 3 queued", in the API's counts; statuses without runs are left out. */
export function statusLine(runSet: Pick<RunSetOut, "status_counts" | "run_count">): string {
  const parts = RUN_STATUSES.filter((status) => statusCount(runSet, status) > 0).map(
    (status) => `${String(statusCount(runSet, status))} ${RUN_STATUS_LABELS[status].toLowerCase()}`,
  );
  return parts.length === 0 ? "No runs" : parts.join(" · ");
}

function processingText(processing: ProcessingState): string {
  if (processing.failure !== null) {
    return processing.failure.retrying
      ? `Processing the queued runs failed: ${processing.failure.message} Trying again shortly.`
      : `Processing the queued runs stopped: ${processing.failure.message}`;
  }
  if (processing.busy) {
    // HTTP 202: not a failure. Another page runs this run set's batch; this one waits.
    return "Processing the queued runs. A batch of this run set is already running, for example in another tab; the page asks again shortly.";
  }
  const batch = processing.lastBatch;
  if (batch === null) return "Processing the queued runs.";
  return `Processing the queued runs. The last batch ran ${String(batch.executed)} ${
    batch.executed === 1 ? "run" : "runs"
  } in ${formatDuration(batch.duration_ms)}; ${String(batch.queued_remaining)} still queued.`;
}

export interface RunSetStatusProps {
  runSet: RunSetOut;
  /** Present on the owner's page, which processes its own queue (ADR 0006). */
  processing?: ProcessingState;
}

/** Run counts by status, and what the page is doing about the queue. */
export function RunSetStatus({ runSet, processing }: RunSetStatusProps) {
  const active = activeRunCount(runSet) > 0;
  const waitingManual = statusCount(runSet, "awaiting_manual");
  const waitingImport = statusCount(runSet, "awaiting_import");
  let message: string;
  if (processing?.active) message = processingText(processing);
  else if (active)
    message = "Runs are waiting in the queue; the schedule processes them every minute.";
  else message = "Every automated run that executes in the service has finished.";

  return (
    <div className="flex flex-col gap-xs">
      <p className="type-label-md text-primary tabular-nums">
        {String(runSet.run_count)} {runSet.run_count === 1 ? "run" : "runs"}: {statusLine(runSet)}
      </p>
      <p role="status" className="type-body-sm text-secondary">
        {message}
      </p>
      {waitingManual > 0 ? (
        <p className="type-body-sm text-secondary">
          {String(waitingManual)} manual {waitingManual === 1 ? "run waits" : "runs wait"} for a
          recorded result on the Runs page.
        </p>
      ) : null}
      {waitingImport > 0 ? (
        <p className="type-body-sm text-secondary">
          {String(waitingImport)} {waitingImport === 1 ? "run waits" : "runs wait"} for a manifest
          made outside the service.
        </p>
      ) : null}
    </div>
  );
}

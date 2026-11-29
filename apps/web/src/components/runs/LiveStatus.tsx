import { useRunSetProcessing, type ProcessingState } from "../../api/run-sets";
import { LIVE_INTERVAL_MS, useRunsProcessing } from "../../api/runs";
import { formatDuration } from "../../lib/format";

function plural(count: number, one: string, many: string): string {
  return `${String(count)} ${count === 1 ? one : many}`;
}

/** One sentence about what the page's processing of one queue did last. */
export function processingSentence(queue: string, processing: ProcessingState): string {
  const { failure, busy, lastBatch } = processing;
  if (failure !== null) {
    return `Processing ${queue} failed: ${failure.message} ${
      failure.retrying
        ? "The page tries again shortly."
        : "Results still arrive from the minute schedule."
    }`;
  }
  if (busy) {
    return `A batch of ${queue} is already running, for example in another tab. The page asks again shortly.`;
  }
  if (lastBatch === null) return `Processing ${queue}.`;
  return `Processing ${queue}: the last batch ran ${plural(lastBatch.executed, "run", "runs")} in ${formatDuration(
    lastBatch.duration_ms,
  )}; ${String(lastBatch.queued_remaining)} still queued.`;
}

/**
 * Processes one run set's queued runs while the page is open (ADR 0006,
 * run-sets.ts useRunSetProcessing, which also refreshes the runs list and the
 * matrix when a batch moved runs) and says what the last batch did.
 */
function RunSetProcessor({ runSetId, name }: { runSetId: number; name: string }) {
  const processing = useRunSetProcessing(runSetId, true);
  return <p>{processingSentence(`the queued runs of ${name}`, processing)}</p>;
}

/**
 * Processes the account's queued runs outside any run set while the page is
 * open (ADR 0006, runs.ts useRunsProcessing), the way a run set page processes
 * its own queue.
 */
function StandaloneProcessor() {
  const processing = useRunsProcessing(true);
  return <p>{processingSentence("your queued runs outside run sets", processing)}</p>;
}

export interface LiveStatusProps {
  /** Loaded runs that are pending, queued or running. */
  activeRuns: number;
  /** Of those, the ones outside any run set, processed through POST /api/runs/process. */
  outsideRunSets: number;
  /** Run sets with queued runs, processed while the page is open. */
  runSets: readonly { id: number; name: string }[];
}

/**
 * The status line while runs are queued: what the page does to get their
 * results (ADR 0006). Static text: nothing loops or pulses.
 */
export function LiveStatus({ activeRuns, outsideRunSets, runSets }: LiveStatusProps) {
  return (
    <div role="status" className="flex flex-col gap-xs type-body-sm text-primary">
      {activeRuns > 0 ? (
        <p>
          {plural(activeRuns, "run is", "runs are")} queued or running. This page looks again every{" "}
          {formatDuration(LIVE_INTERVAL_MS)}.
        </p>
      ) : null}
      {runSets.map((runSet) => (
        <RunSetProcessor key={runSet.id} runSetId={runSet.id} name={runSet.name} />
      ))}
      {outsideRunSets > 0 ? <StandaloneProcessor /> : null}
    </div>
  );
}

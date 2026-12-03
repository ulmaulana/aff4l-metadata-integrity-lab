import type { Result, RunStatus, Verdict } from "../api/types";

/** The four results of a run (PRD section 5). */
export type RunResult = Result;

/** The verdict of the baseline run M12 (PRD section 5, ADR 0002). */
export type BaselineVerdict = Verdict;

export const RUN_RESULT_LABELS: Readonly<Record<RunResult, string>> = {
  detected: "Detected",
  missed: "Missed",
  error: "Error",
  not_supported: "Not supported",
};

export const BASELINE_VERDICT_LABELS: Readonly<Record<BaselineVerdict, string>> = {
  valid: "Valid",
  invalid: "Invalid",
  error: "Error",
};

export const RUN_RESULTS: readonly RunResult[] = ["detected", "missed", "error", "not_supported"];
export const BASELINE_VERDICTS: readonly BaselineVerdict[] = ["valid", "invalid", "error"];

/** Human labels for run lifecycle statuses. */
export const RUN_STATUS_LABELS: Readonly<Record<RunStatus, string>> = {
  pending: "Pending",
  queued: "Queued",
  running: "Running",
  finished: "Finished",
  awaiting_manual: "Awaiting manual result",
  awaiting_import: "Awaiting import",
};

/** A run the queue has not finished yet, drawn with a mark of its own until its dot fills. */
export type RunProgress = "queued" | "running";

export const RUN_PROGRESS_LABELS: Readonly<Record<RunProgress, string>> = {
  queued: "Queued",
  running: "Running",
};

export const RUN_PROGRESSES: readonly RunProgress[] = ["queued", "running"];

/**
 * The progress mark of a run status: a pending run (waiting for a queue slot)
 * and a queued run wait, a running run runs; finished runs and runs awaiting a
 * manual result or an import have none.
 */
export function runProgress(status: RunStatus | null): RunProgress | null {
  if (status === "pending" || status === "queued") return "queued";
  if (status === "running") return "running";
  return null;
}

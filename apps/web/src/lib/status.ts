import type { Result, Verdict } from "../api/types";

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

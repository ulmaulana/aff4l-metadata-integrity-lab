import { ApiError, MissingCsrfTokenError, NetworkError, describeApiError } from "../../api/client";
import { RUN_STATUS_LABELS } from "../../api/run-sets";
import type { RunOut, RunStatus } from "../../api/runs";
import { BASELINE_VERDICT_LABELS, RUN_RESULT_LABELS } from "../../lib/status";

/**
 * One sentence about a failure, safe to show: the api's own message for api
 * errors (describeApiError), otherwise the message of the error, which this
 * app writes itself (file checks, upload steps).
 */
export function errorText(error: unknown): string {
  if (
    error instanceof ApiError ||
    error instanceof NetworkError ||
    error instanceof MissingCsrfTokenError
  ) {
    return describeApiError(error);
  }
  return error instanceof Error ? error.message : String(error);
}

/** What a status means, for the detail of a run that has not finished. */
export const RUN_STATUS_DESCRIPTIONS: Readonly<Record<RunStatus, string>> = {
  pending: "The run waits for one of your queue slots (20 at once).",
  queued: "The run is in the queue and starts in the next batch.",
  running: "The verifier is running.",
  finished: "The run finished.",
  awaiting_manual:
    "This verifier is run by hand. Download the mutated container, run the verifier and record what it reported.",
  awaiting_import:
    "This verifier runs outside the service. Its manifest is made with the command-line tool and imported into the run set.",
};

/** "Detected", "Valid", "Queued" ...: the word that always accompanies a run's mark. */
export function runStatusWord(run: Pick<RunOut, "status" | "result" | "baseline_verdict">): string {
  if (run.baseline_verdict !== null) return BASELINE_VERDICT_LABELS[run.baseline_verdict];
  if (run.result !== null) return RUN_RESULT_LABELS[run.result];
  return RUN_STATUS_LABELS[run.status];
}

/** The flags a run carries everywhere it appears (PRD F6, F8). */
export function runFlags(
  run: Pick<RunOut, "manual" | "imported" | "capability_confirmed" | "requested_by_owner">,
): string[] {
  const flags: string[] = [];
  if (run.manual) flags.push("Manually recorded");
  if (run.imported) flags.push("Imported");
  if (!run.capability_confirmed) flags.push("Capability unconfirmed");
  // An examiner's re-run through a share link: listed, never a matrix cell or baseline.
  if (!run.requested_by_owner) flags.push("Requested through a share link");
  return flags;
}

/**
 * Whether the run's manifest records a sandbox, as words (ADR 0006: runs execute
 * in the api process and record "not sandboxed"). Null until the run has a manifest.
 */
export function sandboxWord(run: Pick<RunOut, "sandboxed">): string | null {
  if (run.sandboxed === null) return null;
  return run.sandboxed ? "Sandboxed" : "Not sandboxed";
}

export function verifierLabel(verifier: RunOut["verifier"]): string {
  return `${verifier.display_name} ${verifier.version}`;
}

/** "run 42, M3 on Reference verifier 1.0.0, Manually recorded": names a run for assistive technology. */
export function runName(run: RunOut): string {
  const flags = runFlags(run).map((flag) => flag.toLowerCase());
  return [
    `run ${String(run.id)}`,
    `${run.catalog_id} on ${verifierLabel(run.verifier)}`,
    ...flags,
  ].join(", ");
}

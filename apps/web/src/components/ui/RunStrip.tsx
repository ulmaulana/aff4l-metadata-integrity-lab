import { Link } from "react-router";
import { cn } from "../../lib/cn";
import {
  BASELINE_VERDICTS,
  BASELINE_VERDICT_LABELS,
  RUN_RESULTS,
  RUN_RESULT_LABELS,
  type BaselineVerdict,
  type RunResult,
} from "../../lib/status";
import { formatTimestamp } from "../../lib/time";
import { StatusMark, type StatusMarkProps } from "./StatusMark";

interface RunStripRunCommon {
  id: string;
  /** ISO 8601 instant the run finished; the strip is ordered by it. */
  finishedAt: string;
  /** What ran, for example "M3 on reference verifier". */
  description: string;
  /** Route of the run's detail, if it can be opened. */
  to?: string;
}

/**
 * One finished run: a mutation run with its result, or a baseline run (M12)
 * with its verdict (ADR 0002), so every run of a list appears in time order.
 */
export type RunStripRun = RunStripRunCommon &
  ({ result: RunResult; baseline?: undefined } | { baseline: BaselineVerdict; result?: undefined });

export interface RunStripProps {
  /** Accessible name of the strip, for example "Runs of run set demo-01 in time order". */
  label: string;
  runs: readonly RunStripRun[];
  className?: string;
}

type Mark = { result: RunResult } | { baseline: BaselineVerdict };

function markOf(run: RunStripRun): Mark {
  return run.result === undefined ? { baseline: run.baseline } : { result: run.result };
}

/** "Detected", or "Valid (baseline verdict)": the word in a run's accessible name. */
function markWord(run: RunStripRun): string {
  return run.result === undefined
    ? `${BASELINE_VERDICT_LABELS[run.baseline]} (baseline verdict)`
    : RUN_RESULT_LABELS[run.result];
}

/**
 * The legend lists each shape present once, results first. A baseline Error
 * has the same shape and word as a result Error, so it is listed only when no
 * run has the result Error.
 */
function legendMarks(runs: readonly RunStripRun[]): Mark[] {
  const results = RUN_RESULTS.filter((result) => runs.some((run) => run.result === result));
  const verdicts = BASELINE_VERDICTS.filter(
    (verdict) =>
      runs.some((run) => run.baseline === verdict) &&
      !(verdict === "error" && results.includes("error")),
  );
  return [...results.map((result) => ({ result })), ...verdicts.map((baseline) => ({ baseline }))];
}

function markKey(mark: Mark): string {
  return "result" in mark ? mark.result : `baseline-${mark.baseline}`;
}

/** A dotted ash baseline with one 14px status mark per run, in time order. */
export function RunStrip({ label, runs, className }: RunStripProps) {
  const ordered = [...runs].sort((a, b) => Date.parse(a.finishedAt) - Date.parse(b.finishedAt));
  const legend = legendMarks(ordered);

  return (
    <div className={cn("flex flex-col gap-sm", className)}>
      <ol aria-label={label} className="flex flex-wrap">
        {ordered.map((run) => {
          const name = `${run.description}: ${markWord(run)}, ${formatTimestamp(run.finishedAt)}`;
          const markProps: StatusMarkProps = { ...markOf(run), size: "sm", labelMode: "none" };
          const mark = <StatusMark {...markProps} />;
          return (
            <li key={run.id} className="relative flex size-6 items-center justify-center">
              {/* Baseline segment: round 2px ash dots on a 6px pitch, continuous across items. */}
              <svg
                aria-hidden="true"
                focusable="false"
                className="absolute inset-x-0 top-[11px] h-0.5 w-full"
              >
                <line
                  x1="1"
                  y1="1"
                  x2="100%"
                  y2="1"
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeDasharray="0 6"
                  className="stroke-ash"
                />
              </svg>
              {run.to === undefined ? (
                <span role="img" aria-label={name} className="relative flex">
                  {mark}
                </span>
              ) : (
                <Link
                  to={run.to}
                  aria-label={name}
                  className="relative flex size-6 items-center justify-center"
                >
                  {mark}
                </Link>
              )}
            </li>
          );
        })}
      </ol>
      {legend.length === 0 ? null : (
        <ul aria-label="Legend" className="flex flex-wrap gap-x-md gap-y-xs">
          {legend.map((mark) => {
            const markProps: StatusMarkProps = { ...mark, size: "sm" };
            return (
              <li key={markKey(mark)}>
                <StatusMark {...markProps} />
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

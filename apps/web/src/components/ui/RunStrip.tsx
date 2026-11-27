import { Link } from "react-router";
import { cn } from "../../lib/cn";
import { RUN_RESULTS, RUN_RESULT_LABELS, type RunResult } from "../../lib/status";
import { formatTimestamp } from "../../lib/time";
import { StatusMark } from "./StatusMark";

export interface RunStripRun {
  id: string;
  result: RunResult;
  /** ISO 8601 instant the run finished; the strip is ordered by it. */
  finishedAt: string;
  /** What ran, for example "M3 on reference verifier". */
  description: string;
  /** Route of the run's detail, if it can be opened. */
  to?: string;
}

export interface RunStripProps {
  /** Accessible name of the strip, for example "Runs of run set demo-01 in time order". */
  label: string;
  runs: readonly RunStripRun[];
  className?: string;
}

/** A dotted ash baseline with one 14px status mark per run, in time order. */
export function RunStrip({ label, runs, className }: RunStripProps) {
  const ordered = [...runs].sort((a, b) => Date.parse(a.finishedAt) - Date.parse(b.finishedAt));
  const present = RUN_RESULTS.filter((result) => ordered.some((run) => run.result === result));

  return (
    <div className={cn("flex flex-col gap-sm", className)}>
      <ol aria-label={label} className="flex flex-wrap">
        {ordered.map((run) => {
          const name = `${run.description}: ${RUN_RESULT_LABELS[run.result]}, ${formatTimestamp(run.finishedAt)}`;
          const mark = <StatusMark result={run.result} size="sm" labelMode="none" />;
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
      {present.length === 0 ? null : (
        <ul aria-label="Legend" className="flex flex-wrap gap-x-md gap-y-xs">
          {present.map((result) => (
            <li key={result}>
              <StatusMark result={result} size="sm" />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

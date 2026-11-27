import { useId, type ReactNode } from "react";
import { Link } from "react-router";
import type {
  ColumnSummaryOut,
  MatrixCellOut,
  MatrixOut,
  MutationId,
  PlanVerifierOut,
  Verdict,
} from "../../api/types";
import { cn } from "../../lib/cn";
import {
  BASELINE_VERDICTS,
  BASELINE_VERDICT_LABELS,
  RUN_RESULTS,
  RUN_RESULT_LABELS,
} from "../../lib/status";
import { StatusMark } from "../ui/StatusMark";

const BASELINE: MutationId = "M12";

/** The parts of the API's matrix response the component renders. */
export type CoverageMatrixData = Pick<
  MatrixOut,
  | "rows"
  | "columns"
  | "cells"
  | "column_summaries"
  | "row_summaries"
  | "detected_total"
  | "supported_total"
>;

export interface CoverageMatrixProps {
  /** Names the matrix, for example "Coverage matrix, SHA-256, detached CMS". */
  caption: string;
  /** The matrix as the API computed it; the browser does no coverage arithmetic. */
  matrix: CoverageMatrixData;
  /** Versions of the run set's verifiers (run set plan), shown and spoken with each name. */
  verifiers: readonly Pick<PlanVerifierOut, "key" | "version">[];
  /** Mutation titles from the catalog, by mutation id. */
  mutationTitles: Readonly<Partial<Record<MutationId, string>>>;
  /** Route of a run's detail. Cells without a run are not links. */
  runHref?: (runId: number) => string;
  className?: string;
}

/** Engraved separation: dark below each row, light above the next one. */
const rowBorders = "border-t border-b border-t-hairline-light border-b-hairline-dark";

function notCountedReason(verdict: Verdict | null): string {
  return verdict === null ? "No baseline yet" : `Baseline ${BASELINE_VERDICT_LABELS[verdict]}`;
}

function DottedFrame() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      data-flag="not-counted"
      viewBox="0 0 44 44"
      className="pointer-events-none absolute inset-0 size-11"
    >
      <rect
        x="1"
        y="1"
        width="42"
        height="42"
        fill="none"
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeDasharray="0 4"
        className="stroke-graphite"
      />
    </svg>
  );
}

function FlagMarks({ cell }: { cell: MatrixCellOut }) {
  return (
    <>
      {cell.manual ? (
        <span
          aria-hidden="true"
          data-flag="manual"
          className="absolute top-1 right-1 size-1.5 bg-primary"
        />
      ) : null}
      {cell.capability_confirmed ? null : (
        <span
          aria-hidden="true"
          data-flag="unconfirmed"
          className="absolute right-1 bottom-1 size-1.5 border border-primary"
        />
      )}
    </>
  );
}

/** A 44px target holding a 28px mark. Cells never contain text. */
function CellControl({
  name,
  to,
  children,
}: {
  name: string;
  to: string | undefined;
  children: ReactNode;
}) {
  const className = "relative mx-auto flex size-11 items-center justify-center";
  if (to !== undefined) {
    return (
      <Link to={to} aria-label={name} className={className}>
        {children}
      </Link>
    );
  }
  return (
    <span role="img" aria-label={name} className={className}>
      {children}
    </span>
  );
}

interface ColumnInfo {
  key: string;
  label: string;
  name: string;
  version: string | undefined;
  summary: ColumnSummaryOut | undefined;
}

/**
 * Mutations as rows, verifiers as columns, one 28px status mark per cell.
 * Presentational: every count comes from the API (coverage_core builds the
 * matrix, keeps the latest run per cell and gates each verifier on its
 * baseline), so the browser only renders it.
 */
export function CoverageMatrix({
  caption,
  matrix,
  verifiers,
  mutationTitles,
  runHref,
  className,
}: CoverageMatrixProps) {
  const captionId = useId();
  const cellIndex = new Map(
    matrix.cells.map((cell) => [`${cell.mutation}\u0000${cell.verifier}`, cell]),
  );
  const columns: ColumnInfo[] = matrix.columns.map((column) => {
    const version = verifiers.find((verifier) => verifier.key === column.key)?.version;
    return {
      key: column.key,
      name: column.display_name,
      version,
      label: version === undefined ? column.display_name : `${column.display_name} ${version}`,
      summary: matrix.column_summaries.find((summary) => summary.verifier === column.key),
    };
  });
  const countedColumns = columns.filter((column) => column.summary?.counts === true).length;
  const rowSummaries = new Map(matrix.row_summaries.map((summary) => [summary.mutation, summary]));

  function renderCell(mutation: MutationId, column: ColumnInfo) {
    const cell = cellIndex.get(`${mutation}\u0000${column.key}`);
    const isBaseline = mutation === BASELINE;
    const counted = column.summary?.counts === true;
    const parts: string[] = [];
    let mark: ReactNode = null;

    if (isBaseline) {
      const verdict = cell?.baseline_verdict ?? null;
      parts.push(verdict === null ? "No baseline verdict yet" : BASELINE_VERDICT_LABELS[verdict]);
      if (verdict !== null) mark = <StatusMark baseline={verdict} size="lg" labelMode="none" />;
    } else {
      const result = cell?.result ?? null;
      parts.push(result === null ? "No result yet" : RUN_RESULT_LABELS[result]);
      if (result !== null) mark = <StatusMark result={result} size="lg" labelMode="none" />;
    }
    if (cell?.manual === true) parts.push("manually recorded");
    if (cell !== undefined && !cell.capability_confirmed) parts.push("capability unconfirmed");
    const notCounted = !isBaseline && !counted;
    if (notCounted) {
      parts.push(`not counted (${notCountedReason(column.summary?.baseline_verdict ?? null)})`);
    }

    const runId = cell?.run_id ?? null;
    return (
      <CellControl
        name={`${mutation} × ${column.label}: ${parts.join(", ")}`}
        to={runId === null || runHref === undefined ? undefined : runHref(runId)}
      >
        {notCounted ? <DottedFrame /> : null}
        {mark}
        {cell === undefined ? null : <FlagMarks cell={cell} />}
      </CellControl>
    );
  }

  return (
    <div className={cn("flex min-w-0 flex-col gap-lg", className)}>
      <div
        role="region"
        aria-labelledby={captionId}
        tabIndex={0}
        className="max-w-full overflow-x-auto"
      >
        <table className="border-separate border-spacing-0 border-b border-b-hairline-light text-primary">
          <caption id={captionId} className="pb-sm text-left type-label-md text-secondary">
            {caption}
          </caption>
          <thead>
            <tr>
              <th
                scope="col"
                className="border-b border-b-hairline-dark px-sm py-sm text-left align-bottom type-label-sm text-secondary"
              >
                Mutation
              </th>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className="min-w-24 border-b border-b-hairline-dark px-sm py-sm text-center align-bottom"
                >
                  <span className="flex flex-col items-center gap-xs">
                    <span className="type-label-md text-primary">{column.name}</span>
                    {column.version === undefined ? null : (
                      <span className="type-code-sm text-secondary">{column.version}</span>
                    )}
                    {column.summary?.counts === true ? null : (
                      <span className="type-label-sm text-primary">
                        Not counted: {notCountedReason(column.summary?.baseline_verdict ?? null)}
                      </span>
                    )}
                  </span>
                </th>
              ))}
              <th
                scope="col"
                className="border-b border-b-hairline-dark px-sm py-sm text-right align-bottom type-label-sm text-secondary"
              >
                detected / supported
              </th>
            </tr>
          </thead>
          <tbody>
            {matrix.rows.map((mutation) => {
              const isBaseline = mutation === BASELINE;
              const summary = rowSummaries.get(mutation);
              return (
                <tr key={mutation} data-row={isBaseline ? "baseline" : undefined}>
                  <th
                    scope="row"
                    className={cn(rowBorders, "min-w-36 px-sm py-xs text-left align-middle")}
                  >
                    <span className="flex flex-col gap-xs">
                      <span className="type-label-md text-primary">{mutation}</span>
                      {mutationTitles[mutation] === undefined ? null : (
                        <span className="type-body-sm text-secondary">
                          {mutationTitles[mutation]}
                        </span>
                      )}
                      {isBaseline ? (
                        <span className="type-label-sm text-secondary">
                          Baseline verdict, not counted in coverage
                        </span>
                      ) : null}
                    </span>
                  </th>
                  {columns.map((column) => (
                    <td key={column.key} className={cn(rowBorders, "p-0 align-middle")}>
                      {renderCell(mutation, column)}
                    </td>
                  ))}
                  <td className={cn(rowBorders, "px-sm text-right align-middle")}>
                    {isBaseline || summary === undefined ? (
                      <span className="type-label-sm text-secondary">Not counted</span>
                    ) : (
                      <span className="type-label-md text-primary tabular-nums">
                        {summary.detected} / {summary.supported}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr data-row="coverage">
              <th scope="row" className={cn(rowBorders, "px-sm py-sm text-left align-middle")}>
                <span className="flex flex-col gap-xs">
                  <span className="type-label-md text-primary">Coverage</span>
                  <span className="type-label-sm text-secondary">detected / supported</span>
                </span>
              </th>
              {columns.map((column) => (
                <td
                  key={column.key}
                  className={cn(rowBorders, "px-sm py-sm text-center align-middle")}
                >
                  {column.summary?.counts === true ? (
                    <span className="type-label-md text-primary tabular-nums">
                      {column.summary.detected} / {column.summary.supported}
                    </span>
                  ) : (
                    <span className="flex flex-col items-center gap-xs">
                      <span className="type-label-md text-primary">Not counted</span>
                      <span className="type-label-sm text-secondary">
                        {notCountedReason(column.summary?.baseline_verdict ?? null)}
                      </span>
                    </span>
                  )}
                </td>
              ))}
              <td className={rowBorders} />
            </tr>
            <tr data-row="total">
              <th
                scope="row"
                className={cn(rowBorders, "px-sm py-sm text-left align-middle type-label-md")}
              >
                Total
              </th>
              <td
                colSpan={columns.length + 1}
                className={cn(rowBorders, "px-sm py-sm text-center align-middle")}
              >
                <span className="type-label-md text-primary tabular-nums">
                  {matrix.detected_total} / {matrix.supported_total}
                </span>{" "}
                <span className="type-label-sm text-secondary">
                  detected / supported across {countedColumns} counted{" "}
                  {countedColumns === 1 ? "verifier" : "verifiers"}
                </span>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      <CoverageLegend />
    </div>
  );
}

/** Pairs every mark with its word, and explains the cell flags. */
export function CoverageLegend() {
  return (
    <div className="flex flex-col gap-sm">
      <p className="type-label-sm text-secondary">Legend</p>
      <ul aria-label="Results" className="flex flex-wrap gap-x-lg gap-y-sm">
        {RUN_RESULTS.map((result) => (
          <li key={result}>
            <StatusMark result={result} />
          </li>
        ))}
      </ul>
      <ul aria-label="Baseline verdicts (M12)" className="flex flex-wrap gap-x-lg gap-y-sm">
        {BASELINE_VERDICTS.map((verdict) => (
          <li key={verdict} className="inline-flex items-center gap-sm">
            <StatusMark baseline={verdict} />
            <span className="type-label-sm text-secondary">baseline</span>
          </li>
        ))}
      </ul>
      <ul aria-label="Cell flags" className="flex flex-wrap gap-x-lg gap-y-sm">
        <li className="inline-flex items-center gap-sm">
          <span aria-hidden="true" className="size-1.5 bg-primary" />
          <span className="type-label-md text-primary">Manually recorded</span>
        </li>
        <li className="inline-flex items-center gap-sm">
          <span aria-hidden="true" className="size-1.5 border border-primary" />
          <span className="type-label-md text-primary">Capability unconfirmed</span>
        </li>
        <li className="inline-flex items-center gap-sm">
          <svg aria-hidden="true" focusable="false" viewBox="0 0 20 20" className="size-5">
            <rect
              x="1"
              y="1"
              width="18"
              height="18"
              fill="none"
              strokeWidth={1.5}
              strokeLinecap="round"
              strokeDasharray="0 4"
              className="stroke-graphite"
            />
          </svg>
          <span className="type-label-md text-primary">Not counted: the baseline is not Valid</span>
        </li>
      </ul>
    </div>
  );
}

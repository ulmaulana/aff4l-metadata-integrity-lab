import { useMemo, type ReactNode } from "react";
import type { MutationId, RunOut } from "../../api/runs";
import { formatTimestamp } from "../../lib/time";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { StatusMark } from "../ui/StatusMark";
import { FlagList } from "./fields";
import { profileLabel } from "../run-sets/profile";
import { runFlags, runName, runStatusWord, sandboxWord, verifierLabel } from "./run-format";

/** The mark and its word for a finished run; the status word for any other. */
export function RunStatusCell({ run }: { run: RunOut }) {
  if (run.baseline_verdict !== null) return <StatusMark baseline={run.baseline_verdict} />;
  if (run.result !== null) return <StatusMark result={run.result} />;
  return <span className="type-label-md whitespace-nowrap text-primary">{runStatusWord(run)}</span>;
}

const column = dataTableColumnHelper<RunOut>();

function runColumns(mutationTitles: Readonly<Partial<Record<MutationId, string>>>) {
  return column.columns([
    column.accessor("id", {
      header: "Run",
      meta: { mono: true, align: "end" },
      cell: (info) => String(info.getValue()),
    }),
    column.accessor("catalog_id", {
      header: "Mutation",
      cell: (info) => {
        const id = info.getValue();
        const title = mutationTitles[id];
        return (
          <span className="type-label-md whitespace-nowrap text-primary" title={title}>
            {id}
            {title === undefined ? null : <span className="sr-only">: {title}</span>}
          </span>
        );
      },
    }),
    column.accessor("verifier", {
      header: "Verifier",
      cell: (info) => <span className="whitespace-nowrap">{verifierLabel(info.getValue())}</span>,
    }),
    column.accessor("profile", {
      header: "Profile",
      cell: (info) => <span className="whitespace-nowrap">{profileLabel(info.getValue())}</span>,
    }),
    column.display({
      id: "result",
      header: "Result",
      cell: (info) => <RunStatusCell run={info.row.original} />,
    }),
    column.display({
      id: "flags",
      header: "Flags",
      cell: (info) => {
        const sandbox = sandboxWord(info.row.original);
        const flags = [...runFlags(info.row.original), ...(sandbox === null ? [] : [sandbox])];
        return flags.length === 0 ? (
          <span className="type-body-sm text-secondary">None</span>
        ) : (
          <FlagList flags={flags} />
        );
      },
    }),
    column.accessor("finished_at", {
      header: "Finished",
      meta: { mono: true },
      cell: (info) => {
        const finished = info.getValue();
        return finished === null ? (
          <span className="whitespace-nowrap">Not finished</span>
        ) : (
          <time dateTime={finished} className="whitespace-nowrap">
            {formatTimestamp(finished)}
          </time>
        );
      },
    }),
  ]);
}

export interface RunsTableProps {
  runs: RunOut[];
  mutationTitles: Readonly<Partial<Record<MutationId, string>>>;
  /** The expanded detail of a run; without it the rows do not expand. */
  renderDetail?: (run: RunOut) => ReactNode;
  /** Expanded runs (by id), when the page controls them, for example for ?run=<id>. */
  expandedRunIds?: ReadonlySet<string>;
  onExpandedChange?: (runIds: ReadonlySet<string>) => void;
  /** A run whose row takes the focus and scrolls into view when this changes. */
  focusRunId?: string | undefined;
  caption?: string;
}

/** The runs list: one 44px row per run, newest first, each row expandable. */
export function RunsTable({
  runs,
  mutationTitles,
  renderDetail,
  expandedRunIds,
  onExpandedChange,
  focusRunId,
  caption = "Runs",
}: RunsTableProps) {
  const columns = useMemo(() => runColumns(mutationTitles), [mutationTitles]);
  if (renderDetail === undefined) {
    return (
      <DataTable
        caption={caption}
        captionHidden
        columns={columns}
        data={runs}
        getRowId={(run) => String(run.id)}
      />
    );
  }
  return (
    <DataTable
      caption={caption}
      captionHidden
      columns={columns}
      data={runs}
      getRowId={(run) => String(run.id)}
      getRowLabel={runName}
      renderExpandedRow={renderDetail}
      expandedRowIds={expandedRunIds}
      onExpandedChange={onExpandedChange}
      focusRowId={focusRunId}
    />
  );
}

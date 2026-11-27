import {
  createColumnHelper,
  tableFeatures,
  useTable,
  type ColumnDef,
  type RowData,
} from "@tanstack/react-table";
import { Fragment, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cn } from "../../lib/cn";
import { IconButton } from "./IconButton";

export interface DataTableColumnMeta {
  /** Text aligns left; numerals and digests align right (DESIGN.md "Layout"). */
  align?: "start" | "end";
  /** Set file names, digests and timestamps in Martian Mono. */
  mono?: boolean;
}

/** Type-only slot that types `columnDef.meta` for this feature set. */
const columnMeta: DataTableColumnMeta = {};

export const dataTableFeatures = tableFeatures({ columnMeta });
export type DataTableFeatures = typeof dataTableFeatures;
export type DataTableColumns<TData extends RowData> = readonly ColumnDef<
  DataTableFeatures,
  TData
>[];

/** Column helper bound to the DataTable feature set. */
export function dataTableColumnHelper<TData extends RowData>() {
  return createColumnHelper<DataTableFeatures, TData>();
}

interface DataTableBaseProps<TData extends RowData> {
  /** Names the table for assistive technology. */
  caption: string;
  /** Keeps the caption for assistive technology but hides it visually. */
  captionHidden?: boolean;
  columns: DataTableColumns<TData>;
  data: TData[];
  getRowId: (row: TData) => string;
  className?: string;
}

interface ExpandableProps<TData> {
  /** Content shown below a row when it is expanded. It pushes the next rows down. */
  renderExpandedRow: (row: TData) => ReactNode;
  /** Short name of the row for the disclosure button, for example "run 42". */
  getRowLabel: (row: TData) => string;
}

export type DataTableProps<TData extends RowData> = DataTableBaseProps<TData> &
  (ExpandableProps<TData> | { renderExpandedRow?: undefined; getRowLabel?: undefined });

/** Engraved separation between rows: dark below a row, light above the next one. */
const cellBorders = "border-t border-b border-t-hairline-light border-b-hairline-dark";

/** Closing time of an expanded row (DESIGN.md "Motion"); the detail row is removed after it. */
const COLLAPSE_MS = 160;

type Expansion = "open" | "closing";

/** A dense table with 44px rows on TanStack Table. */
export function DataTable<TData extends RowData>({
  caption,
  captionHidden = false,
  columns,
  data,
  getRowId,
  renderExpandedRow,
  getRowLabel,
  className,
}: DataTableProps<TData>) {
  const captionId = useId();
  const detailIdPrefix = useId();
  const [expansion, setExpansion] = useState<ReadonlyMap<string, Expansion>>(() => new Map());
  const collapseTimers = useRef(new Map<string, number>());
  const table = useTable({ features: dataTableFeatures, columns, data, getRowId });
  const expandable = renderExpandedRow !== undefined;
  const columnCount = table.getAllLeafColumns().length + (expandable ? 1 : 0);

  useEffect(() => {
    const timers = collapseTimers.current;
    return () => {
      for (const timer of timers.values()) window.clearTimeout(timer);
    };
  }, []);

  // A detail row exists only while its row is open or closing, so assistive
  // technology never meets empty rows. Closing keeps it for the 160ms collapse.
  const toggle = (rowId: string) => {
    const pending = collapseTimers.current.get(rowId);
    if (pending !== undefined) {
      window.clearTimeout(pending);
      collapseTimers.current.delete(rowId);
    }
    if (expansion.get(rowId) !== "open") {
      setExpansion((current) => new Map(current).set(rowId, "open"));
      return;
    }
    setExpansion((current) => new Map(current).set(rowId, "closing"));
    const timer = window.setTimeout(() => {
      collapseTimers.current.delete(rowId);
      setExpansion((current) => {
        if (current.get(rowId) !== "closing") return current;
        const next = new Map(current);
        next.delete(rowId);
        return next;
      });
    }, COLLAPSE_MS);
    collapseTimers.current.set(rowId, timer);
  };

  return (
    <div
      role="region"
      aria-labelledby={captionId}
      tabIndex={0}
      className={cn("max-w-full overflow-x-auto", className)}
    >
      <table className="w-full border-separate border-spacing-0 border-b border-b-hairline-light type-body-sm text-primary">
        <caption
          id={captionId}
          className={captionHidden ? "sr-only" : "pb-sm text-left type-label-md text-secondary"}
        >
          {caption}
        </caption>
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {expandable ? (
                <th scope="col" className="w-11 border-b border-b-hairline-dark">
                  <span className="sr-only">Details</span>
                </th>
              ) : null}
              {group.headers.map((header) => (
                <th
                  key={header.id}
                  scope="col"
                  className={cn(
                    "h-11 border-b border-b-hairline-dark px-sm align-middle type-label-sm text-secondary",
                    header.column.columnDef.meta?.align === "end" ? "text-right" : "text-left",
                  )}
                >
                  {header.isPlaceholder ? null : <table.FlexRender header={header} />}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => {
            const state = expansion.get(row.id);
            const isOpen = state === "open";
            const detailId = `${detailIdPrefix}-${row.id}`;
            return (
              <Fragment key={row.id}>
                <tr className="h-11">
                  {expandable ? (
                    <td className={cn(cellBorders, "px-xs align-middle")}>
                      <IconButton
                        icon={isOpen ? "arrow-down" : "arrow-right"}
                        label={`Details for ${getRowLabel(row.original)}`}
                        aria-expanded={isOpen}
                        aria-controls={state === undefined ? undefined : detailId}
                        onClick={() => {
                          toggle(row.id);
                        }}
                      />
                    </td>
                  ) : null}
                  {row.getAllCells().map((cell) => {
                    const meta = cell.column.columnDef.meta;
                    return (
                      <td
                        key={cell.id}
                        className={cn(
                          cellBorders,
                          "px-sm align-middle",
                          meta?.align === "end" && "text-right tabular-nums",
                          meta?.mono === true && "type-code-sm",
                        )}
                      >
                        <table.FlexRender cell={cell} />
                      </td>
                    );
                  })}
                </tr>
                {expandable && state !== undefined ? (
                  <tr>
                    <td colSpan={columnCount} className={cn(cellBorders, "p-0")}>
                      <div
                        id={detailId}
                        inert={!isOpen}
                        data-state={state}
                        className={cn(
                          "grid transition-[grid-template-rows]",
                          isOpen
                            ? "grid-rows-[1fr] duration-240 ease-expand starting:grid-rows-[0fr]"
                            : "grid-rows-[0fr] duration-160 ease-collapse",
                        )}
                      >
                        <div className="min-h-0 overflow-hidden">
                          <div className="px-sm py-md">{renderExpandedRow(row.original)}</div>
                        </div>
                      </div>
                    </td>
                  </tr>
                ) : null}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

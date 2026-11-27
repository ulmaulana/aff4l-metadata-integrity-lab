import type { ReactNode } from "react";
import { cn } from "../../lib/cn";
import { formatDigest } from "../../lib/format";

export interface DisplayRowProps {
  /** Small gray label above the name, for example "Member". */
  label: string;
  /** The name on the left, for example a container or member name. */
  name: ReactNode;
  /** The display value or digest on the right. Use DisplayNumeral or DigestValue. */
  value: ReactNode;
  /** Lowercase unit label that hangs at the top right of the value ("ms", "runs"). */
  unit?: string;
  className?: string;
}

/**
 * A 96px row: label and name on the left, a display value or digest on the
 * right with its unit at the top right. Wraps below 96px of free width.
 */
export function DisplayRow({ label, name, value, unit, className }: DisplayRowProps) {
  return (
    <div
      className={cn(
        "flex min-h-row-display flex-wrap items-center justify-between gap-x-lg gap-y-sm py-md",
        className,
      )}
    >
      <div className="flex min-w-0 flex-col gap-xs">
        <span className="type-label-sm text-secondary">{label}</span>
        <span className="type-headline-md break-words text-primary">{name}</span>
      </div>
      <div className="ml-auto flex min-w-0 items-start gap-xs text-right">
        <span className="min-w-0">{value}</span>
        {unit === undefined ? null : <span className="type-label-sm text-secondary">{unit}</span>}
      </div>
    </div>
  );
}

/** A display-md numeral for the right side of a display row. */
export function DisplayNumeral({ children }: { children: ReactNode }) {
  return <span className="type-display-md text-primary tabular-nums">{children}</span>;
}

/** A digest in hash-lg Martian Mono, lowercase, in groups of four characters. */
export function DigestValue({ hex }: { hex: string }) {
  return <code className="type-hash-lg break-words text-primary">{formatDigest(hex)}</code>;
}

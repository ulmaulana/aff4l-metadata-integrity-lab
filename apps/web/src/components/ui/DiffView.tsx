import { cn } from "../../lib/cn";

export type DiffLineKind = "context" | "original" | "changed";

export interface DiffLine {
  kind: DiffLineKind;
  text: string;
  /** Line number in the source member; absent for changed lines. */
  originalNumber?: number;
  /** Line number in the mutated member; absent for original lines. */
  changedNumber?: number;
}

export interface DiffViewProps {
  /** File name of the compared member, for example "information.turtle". */
  title: string;
  lines: readonly DiffLine[];
  className?: string;
}

interface KindStyle {
  row: string;
  /** Line numbers are label gray, except on signal, where label gray falls below 4.5:1. */
  gutter: string;
  sign: string;
  word: string;
}

const kindStyles: Readonly<Record<DiffLineKind, KindStyle>> = {
  context: { row: "", gutter: "text-secondary", sign: " ", word: "Unchanged line" },
  original: { row: "bg-on-primary", gutter: "text-secondary", sign: "−", word: "Original line" },
  changed: { row: "bg-tertiary", gutter: "text-primary", sign: "+", word: "Changed line" },
};

const gutterCell = "w-[6ch] shrink-0 pr-sm text-right tabular-nums select-none";

/**
 * A line diff of one metadata member. The original line sits on paper and the
 * changed line on signal, both with ink text; a sign column and a hidden word
 * keep the difference readable without color.
 */
export function DiffView({ title, lines, className }: DiffViewProps) {
  const originalCount = lines.filter((line) => line.kind === "original").length;
  const changedCount = lines.filter((line) => line.kind === "changed").length;

  return (
    <figure className={cn("flex min-w-0 flex-col gap-sm", className)}>
      <figcaption className="flex flex-wrap items-baseline gap-x-md gap-y-xs">
        <span className="type-code-sm text-primary">{title}</span>
        <span className="type-label-sm text-secondary">
          {originalCount} original, {changedCount} changed
        </span>
      </figcaption>
      <div
        role="region"
        aria-label={`Diff of ${title}`}
        tabIndex={0}
        className="max-w-full overflow-x-auto"
      >
        <div className="inline-block min-w-full type-code-md text-primary">
          {lines.map((line, index) => {
            const style = kindStyles[line.kind];
            return (
              <div key={index} data-kind={line.kind} className={cn("flex", style.row)}>
                <span aria-hidden="true" className={cn(gutterCell, style.gutter)}>
                  {line.originalNumber ?? ""}
                </span>
                <span aria-hidden="true" className={cn(gutterCell, style.gutter)}>
                  {line.changedNumber ?? ""}
                </span>
                <span aria-hidden="true" className="w-[3ch] shrink-0 text-center select-none">
                  {style.sign}
                </span>
                <span className="sr-only">{style.word}: </span>
                <span className="pr-md whitespace-pre">{line.text === "" ? " " : line.text}</span>
              </div>
            );
          })}
        </div>
      </div>
    </figure>
  );
}

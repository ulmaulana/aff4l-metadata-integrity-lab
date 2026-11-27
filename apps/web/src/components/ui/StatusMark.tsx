import { cn } from "../../lib/cn";
import {
  BASELINE_VERDICT_LABELS,
  RUN_RESULT_LABELS,
  type BaselineVerdict,
  type RunResult,
} from "../../lib/status";

export type StatusMarkSize = "sm" | "md" | "lg";

const sizeClasses: Readonly<Record<StatusMarkSize, string>> = {
  sm: "size-3.5", // 14px, run strip
  md: "size-5", // 20px, default
  lg: "size-7", // 28px, coverage matrix
};

type MarkShape = RunResult | `baseline-${BaselineVerdict}`;

const shapeClass = "transition-colors";

/** The marks differ in shape, not only in color (DESIGN.md "Status mark"). */
function MarkShapes({ shape }: { shape: MarkShape }) {
  switch (shape) {
    case "detected":
      // Solid ink dot.
      return <circle cx="10" cy="10" r="10" className={cn(shapeClass, "fill-primary")} />;
    case "missed":
      // Solid signal dot with an ink centre.
      return (
        <>
          <circle cx="10" cy="10" r="10" className={cn(shapeClass, "fill-tertiary")} />
          <circle cx="10" cy="10" r="4" className={cn(shapeClass, "fill-primary")} />
        </>
      );
    case "error":
    case "baseline-error":
      // Paper dot with an ink ring and a diagonal bar.
      return (
        <>
          <circle
            cx="10"
            cy="10"
            r="9.25"
            strokeWidth={1.5}
            className={cn(shapeClass, "fill-on-primary stroke-primary")}
          />
          <path d="M5 15L15 5" strokeWidth={2} className={cn(shapeClass, "stroke-primary")} />
        </>
      );
    case "not_supported":
      // Empty graphite ring.
      return (
        <circle
          cx="10"
          cy="10"
          r="9.25"
          strokeWidth={1.5}
          className={cn(shapeClass, "fill-neutral stroke-graphite")}
        />
      );
    case "baseline-valid":
      // Ink ring around a solid ink centre.
      return (
        <>
          <circle
            cx="10"
            cy="10"
            r="9.25"
            strokeWidth={1.5}
            className={cn(shapeClass, "fill-neutral stroke-primary")}
          />
          <circle cx="10" cy="10" r="4.5" className={cn(shapeClass, "fill-primary")} />
        </>
      );
    case "baseline-invalid":
      // Solid signal dot crossed by a horizontal ink bar.
      return (
        <>
          <circle cx="10" cy="10" r="10" className={cn(shapeClass, "fill-tertiary")} />
          <rect x="4.5" y="9" width="11" height="2" className={cn(shapeClass, "fill-primary")} />
        </>
      );
  }
}

/**
 * - `visible`: the word is shown next to the mark (default; DESIGN.md asks for this
 *   at least once per view).
 * - `accessible`: only the mark is shown; the word is its accessible name.
 * - `none`: the mark is hidden from assistive technology because the surrounding
 *   element (a matrix cell link, for example) already names the status.
 */
export type StatusMarkLabelMode = "visible" | "accessible" | "none";

interface StatusMarkCommonProps {
  size?: StatusMarkSize;
  labelMode?: StatusMarkLabelMode;
  className?: string;
}

export type StatusMarkProps = StatusMarkCommonProps &
  ({ result: RunResult; baseline?: never } | { baseline: BaselineVerdict; result?: never });

function describeMark(props: StatusMarkProps): { shape: MarkShape; word: string } {
  if (props.result !== undefined) {
    return { shape: props.result, word: RUN_RESULT_LABELS[props.result] };
  }
  return { shape: `baseline-${props.baseline}`, word: BASELINE_VERDICT_LABELS[props.baseline] };
}

/** A status dot: 14px in the run strip, 20px by default, 28px in the matrix. */
export function StatusMark(props: StatusMarkProps) {
  const { size = "md", labelMode = "visible", className } = props;
  const { shape, word } = describeMark(props);

  const svg = (
    <svg
      viewBox="0 0 20 20"
      focusable="false"
      data-status={shape}
      className={cn(
        "shrink-0 overflow-visible",
        sizeClasses[size],
        labelMode !== "visible" && className,
      )}
      {...(labelMode === "accessible"
        ? { role: "img", "aria-label": word }
        : { "aria-hidden": true })}
    >
      <MarkShapes shape={shape} />
    </svg>
  );

  if (labelMode !== "visible") return svg;
  return (
    <span className={cn("inline-flex items-center gap-sm", className)}>
      {svg}
      <span className="type-label-md text-primary">{word}</span>
    </span>
  );
}

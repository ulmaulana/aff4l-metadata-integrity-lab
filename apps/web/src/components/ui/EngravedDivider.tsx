import { cn } from "../../lib/cn";

export interface EngravedDividerProps {
  /** Horizontal: dark above light. Vertical: dark to the left of light. */
  orientation?: "horizontal" | "vertical";
  className?: string;
}

/** The engraved line: a dark hairline paired with a light one. Decorative. */
export function EngravedDivider({ orientation = "horizontal", className }: EngravedDividerProps) {
  return (
    <div
      aria-hidden="true"
      data-testid="engraved-divider"
      className={cn(
        orientation === "horizontal"
          ? "border-t border-b border-t-hairline-dark border-b-hairline-light"
          : "border-r border-l border-l-hairline-dark border-r-hairline-light",
        className,
      )}
    />
  );
}

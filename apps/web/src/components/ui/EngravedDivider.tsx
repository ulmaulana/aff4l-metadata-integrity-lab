import { cn } from "../../lib/cn";

/** The engraved line: a dark hairline above a light hairline. Decorative. */
export function EngravedDivider({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      data-testid="engraved-divider"
      className={cn("border-t border-b border-t-hairline-dark border-b-hairline-light", className)}
    />
  );
}

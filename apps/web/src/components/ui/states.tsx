import type { ReactNode } from "react";
import { cn } from "../../lib/cn";
import { Button } from "./Button";

export interface EmptyStateProps {
  /** What is missing, for example "No runs yet." */
  title: string;
  /** What belongs here and how to fill it, for example "Run a mutation to see results here." */
  description: string;
  /** The action that fills the page, for example a "Run mutation" button. */
  action?: ReactNode;
  className?: string;
}

/** An empty page says what belongs there and offers the action that fills it. */
export function EmptyState({ title, description, action, className }: EmptyStateProps) {
  return (
    <div className={cn("flex flex-col items-start gap-md py-xl", className)}>
      <div className="flex flex-col gap-xs">
        <p className="type-headline-md text-primary">{title}</p>
        <p className="type-body-md text-secondary">{description}</p>
      </div>
      {action}
    </div>
  );
}

/** Announces that content is loading. Static text: nothing loops or pulses. */
export function LoadingState({ label, className }: { label: string; className?: string }) {
  return (
    <p role="status" className={cn("py-xl type-body-md text-secondary", className)}>
      {label}
    </p>
  );
}

export interface ErrorStateProps {
  /** The step that failed, for example "Verify signature". */
  step: string;
  /** Exit code of the failed process, when there was one. */
  exitCode?: number;
  /** One sentence with what was reported, without file contents or tokens. */
  detail?: string;
  onRetry: () => void;
  retryLabel?: string;
  className?: string;
}

/** An error names the step that failed and the exit code, then offers "Re-run". */
export function ErrorState({
  step,
  exitCode,
  detail,
  onRetry,
  retryLabel = "Re-run",
  className,
}: ErrorStateProps) {
  return (
    <div role="alert" className={cn("flex flex-col items-start gap-md py-xl", className)}>
      <div className="flex flex-col gap-xs">
        <p className="type-headline-md text-primary">
          {exitCode === undefined
            ? `${step} failed.`
            : `${step} failed with exit code ${String(exitCode)}.`}
        </p>
        {detail === undefined ? null : <p className="type-body-md text-secondary">{detail}</p>}
      </div>
      <Button variant="secondary" onClick={onRetry}>
        {retryLabel}
      </Button>
    </div>
  );
}

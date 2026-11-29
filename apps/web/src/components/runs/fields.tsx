import { useId, type ComponentProps, type ReactNode } from "react";
import { cn } from "../../lib/cn";

/** The input-field look of DESIGN.md: paper, ink Martian Mono, square, gray label above. */
const controlClasses = cn(
  "w-full min-w-0 rounded-none border border-graphite bg-on-primary px-3",
  "type-code-md text-primary disabled:cursor-not-allowed disabled:text-secondary",
);

export interface TextAreaFieldProps extends Omit<ComponentProps<"textarea">, "id"> {
  label: string;
  hint?: string;
  error?: string;
}

/** A multi-line input field. */
export function TextAreaField({ label, hint, error, className, ...props }: TextAreaFieldProps) {
  const id = useId();
  const describedBy = [
    hint === undefined ? null : `${id}-hint`,
    error === undefined ? null : `${id}-error`,
  ]
    .filter((value) => value !== null)
    .join(" ");
  return (
    <div className={cn("flex min-w-0 flex-col gap-xs", className)}>
      <label htmlFor={id} className="type-label-md text-secondary">
        {label}
      </label>
      <textarea
        id={id}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={describedBy === "" ? undefined : describedBy}
        className={cn(controlClasses, "min-h-24 py-2")}
        {...props}
      />
      {hint === undefined ? null : (
        <p id={`${id}-hint`} className="type-body-sm text-secondary">
          {hint}
        </p>
      )}
      {error === undefined ? null : (
        <p id={`${id}-error`} className="type-body-sm text-primary">
          {error}
        </p>
      )}
    </div>
  );
}

/** A labelled fact: a small gray label above an ink value. */
export function Fact({
  label,
  children,
  mono = false,
  className,
}: {
  label: string;
  children: ReactNode;
  mono?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-xs", className)}>
      <dt className="type-label-sm text-secondary">{label}</dt>
      <dd
        className={cn("min-w-0 break-words text-primary", mono ? "type-code-sm" : "type-body-sm")}
      >
        {children}
      </dd>
    </div>
  );
}

/** The flags of a run as words (never color alone). */
export function FlagList({ flags, className }: { flags: readonly string[]; className?: string }) {
  if (flags.length === 0) return null;
  return (
    <ul aria-label="Flags" className={cn("flex flex-wrap gap-x-sm gap-y-xs", className)}>
      {flags.map((flag) => (
        <li
          key={flag}
          className="border border-secondary px-xs py-px type-label-sm whitespace-nowrap text-primary"
        >
          {flag}
        </li>
      ))}
    </ul>
  );
}

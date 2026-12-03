import { useId, type ComponentProps, type ReactNode } from "react";
import { cn } from "../../lib/cn";

export interface SelectFieldProps extends Omit<ComponentProps<"select">, "id"> {
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}

/** A square paper select field with Martian Mono values and a label gray heading. */
export function SelectField({
  label,
  hint,
  error,
  className,
  children,
  ...props
}: SelectFieldProps) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy = [hint === undefined ? null : hintId, error === undefined ? null : errorId]
    .filter((value) => value !== null)
    .join(" ");

  return (
    <div className={cn("flex flex-col gap-xs", className)}>
      <label htmlFor={id} className="type-label-md text-secondary">
        {label}
      </label>
      <select
        id={id}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={describedBy === "" ? undefined : describedBy}
        className={cn(
          "h-10 w-full min-w-0 rounded-none border border-graphite bg-on-primary px-3 py-2",
          "type-code-md text-primary disabled:cursor-not-allowed disabled:text-secondary",
        )}
        {...props}
      >
        {children}
      </select>
      {hint === undefined ? null : (
        <p id={hintId} className="type-body-sm text-secondary">
          {hint}
        </p>
      )}
      {error === undefined ? null : (
        <p id={errorId} className="type-body-sm text-primary">
          {error}
        </p>
      )}
    </div>
  );
}

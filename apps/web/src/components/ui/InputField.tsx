import { useId, type ComponentProps } from "react";
import { cn } from "../../lib/cn";

export interface InputFieldProps extends Omit<ComponentProps<"input">, "id"> {
  label: string;
  hint?: string;
  /** Describes what is wrong with the value; also marks the input invalid. */
  error?: string;
}

/** A paper rectangle with ink text in Martian Mono and a gray label above it. */
export function InputField({ label, hint, error, className, ...props }: InputFieldProps) {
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
      <input
        id={id}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={describedBy === "" ? undefined : describedBy}
        className={cn(
          "h-10 w-full min-w-0 rounded-none border border-graphite bg-on-primary px-3 py-2",
          "type-code-md text-primary disabled:cursor-not-allowed disabled:text-secondary",
        )}
        {...props}
      />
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

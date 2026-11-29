import { useId, type ComponentProps } from "react";
import { cn } from "../../lib/cn";

export interface SelectOption {
  value: string;
  label: string;
}

export interface SelectFieldProps extends Omit<ComponentProps<"select">, "id" | "children"> {
  label: string;
  options: readonly SelectOption[];
  hint?: string;
}

/** A native select styled like InputField: paper, ink text, a gray label above. */
export function SelectField({ label, options, hint, className, ...props }: SelectFieldProps) {
  const id = useId();
  const hintId = `${id}-hint`;
  return (
    <div className={cn("flex flex-col gap-xs", className)}>
      <label htmlFor={id} className="type-label-md text-secondary">
        {label}
      </label>
      <select
        id={id}
        aria-describedby={hint === undefined ? undefined : hintId}
        className={cn(
          "h-10 w-full min-w-0 rounded-none border border-graphite bg-on-primary px-3",
          "type-body-sm text-primary disabled:cursor-not-allowed disabled:text-secondary",
        )}
        {...props}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {hint === undefined ? null : (
        <p id={hintId} className="type-body-sm text-secondary">
          {hint}
        </p>
      )}
    </div>
  );
}

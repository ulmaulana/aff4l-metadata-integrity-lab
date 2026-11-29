import { useId, type ComponentProps, type ReactNode } from "react";
import { cn } from "../../lib/cn";

export interface CheckboxProps extends Omit<ComponentProps<"input">, "type" | "id" | "children"> {
  label: ReactNode;
  /** One sentence below the label; read as the checkbox's description. */
  description?: ReactNode;
}

/**
 * A square paper box with an ink check, on a native checkbox. The whole label
 * row is the 44px target. In forced colors the native control is shown.
 */
export function Checkbox({ label, description, className, ...props }: CheckboxProps) {
  const id = useId();
  const descriptionId = `${id}-description`;
  return (
    <div className={cn("flex flex-col", className)}>
      <label
        htmlFor={id}
        className="inline-flex min-h-11 cursor-pointer items-center gap-sm self-start has-disabled:cursor-not-allowed"
      >
        <span className="relative inline-flex size-5 shrink-0">
          <input
            id={id}
            type="checkbox"
            aria-describedby={description === undefined ? undefined : descriptionId}
            className={cn(
              "peer size-5 cursor-pointer appearance-none rounded-none border-[1.5px] border-primary bg-on-primary",
              "transition-colors checked:bg-primary disabled:cursor-not-allowed disabled:border-ash",
              "disabled:checked:bg-ash forced-colors:appearance-auto",
            )}
            {...props}
          />
          <svg
            aria-hidden="true"
            focusable="false"
            viewBox="0 0 20 20"
            fill="none"
            className="pointer-events-none absolute inset-0 hidden size-5 peer-checked:block forced-colors:hidden"
          >
            <path
              d="M5 10.5L8.5 14L15 6.5"
              strokeWidth={1.5}
              strokeLinecap="square"
              className="stroke-on-primary"
            />
          </svg>
        </span>
        <span className="type-label-md text-primary">{label}</span>
      </label>
      {description === undefined ? null : (
        <span id={descriptionId} className="pl-7 type-body-sm text-secondary">
          {description}
        </span>
      )}
    </div>
  );
}

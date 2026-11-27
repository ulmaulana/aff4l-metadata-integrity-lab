import { useId } from "react";
import { cn } from "../../lib/cn";

export interface SegmentedOption<TValue extends string> {
  value: TValue;
  label: string;
}

export interface SegmentedControlProps<TValue extends string> {
  /** Accessible name of the group, for example "Hash algorithm". */
  label: string;
  options: readonly SegmentedOption<TValue>[];
  value: TValue;
  onValueChange: (value: TValue) => void;
  className?: string;
}

/**
 * Two or three square segments that touch. Active is ink with paper text,
 * inactive is paper with ink text.
 *
 * Built on native radio inputs: the browser moves and checks the selection with
 * the arrow keys, with no timing dependency on how fast a key is released.
 */
export function SegmentedControl<TValue extends string>({
  label,
  options,
  value,
  onValueChange,
  className,
}: SegmentedControlProps<TValue>) {
  const name = useId();
  return (
    <div role="radiogroup" aria-label={label} className={cn("inline-flex shrink-0", className)}>
      {options.map((option) => (
        <label
          key={option.value}
          className={cn(
            "inline-flex h-11 cursor-pointer items-center rounded-none px-md type-label-md whitespace-nowrap",
            "bg-on-primary text-primary transition-colors not-has-checked:hover:bg-hairline-light",
            "has-checked:bg-primary has-checked:text-on-primary",
            "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-primary",
            // Forced colors (Windows contrast themes) replace the ink fill with the
            // page background; draw segment edges and paint the checked segment
            // with the system highlight so the selection stays visible.
            "forced-colors:border forced-colors:border-[color:ButtonText]",
            "forced-colors:has-checked:forced-color-adjust-none forced-colors:has-checked:border-[color:Highlight]",
            "forced-colors:has-checked:bg-[color:Highlight] forced-colors:has-checked:text-[color:HighlightText]",
          )}
        >
          <input
            type="radio"
            name={name}
            value={option.value}
            checked={option.value === value}
            onChange={() => {
              onValueChange(option.value);
            }}
            className="sr-only"
          />
          {option.label}
        </label>
      ))}
    </div>
  );
}

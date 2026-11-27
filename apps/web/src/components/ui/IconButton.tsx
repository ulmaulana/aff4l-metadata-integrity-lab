import type { ComponentProps } from "react";
import { cn } from "../../lib/cn";

export type IconName = "plus" | "arrow-right" | "arrow-down";

const iconPaths: Readonly<Record<IconName, string>> = {
  plus: "M8 2.5V13.5M2.5 8H13.5",
  "arrow-right": "M2.5 8H12.5M9 4.5L12.5 8L9 11.5",
  "arrow-down": "M8 2.5V12.5M4.5 9L8 12.5L11.5 9",
};

/** A 16px icon drawn with 1.5px squared strokes in the current text color. */
export function Icon({ name, className }: { name: IconName; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 16 16"
      className={cn("size-4 shrink-0", className)}
      fill="none"
    >
      <path
        d={iconPaths[name]}
        className="stroke-current"
        strokeWidth={1.5}
        strokeLinecap="square"
        strokeLinejoin="miter"
      />
    </svg>
  );
}

export interface IconButtonProps extends Omit<ComponentProps<"button">, "children" | "aria-label"> {
  icon: IconName;
  /** Accessible name; the button shows only the icon. */
  label: string;
}

/** A 36px paper square with a plus or an arrow drawn in ink. */
export function IconButton({ icon, label, className, type, ...props }: IconButtonProps) {
  return (
    <button
      type={type ?? "button"}
      aria-label={label}
      className={cn(
        "inline-flex size-9 shrink-0 items-center justify-center rounded-none",
        "bg-on-primary text-primary transition-colors hover:bg-hairline-light",
        "disabled:cursor-not-allowed disabled:text-ash",
        className,
      )}
      {...props}
    >
      <Icon name={icon} />
    </button>
  );
}

import { cva, type VariantProps } from "class-variance-authority";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "../../lib/cn";

const buttonVariants = cva(
  [
    "inline-flex h-11 shrink-0 items-center justify-center gap-sm rounded-none px-5",
    "type-label-md whitespace-nowrap transition-colors select-none",
    "disabled:cursor-not-allowed aria-disabled:cursor-not-allowed",
  ],
  {
    variants: {
      variant: {
        /** Ink rectangle with paper text. DESIGN.md: one per screen. */
        primary:
          "bg-primary text-on-primary not-disabled:hover:bg-secondary disabled:bg-ash disabled:text-secondary",
        /** Paper rectangle with ink text. */
        secondary:
          "bg-on-primary text-primary not-disabled:hover:bg-hairline-light disabled:text-secondary",
      },
    },
    defaultVariants: { variant: "secondary" },
  },
);

export interface ButtonProps extends ComponentProps<"button">, VariantProps<typeof buttonVariants> {
  /** Renders the single child (for example a router Link) with the button styles. */
  asChild?: boolean;
}

/** Text button. Labels are a verb and its object: "Run mutation", "Export CSV". */
export function Button({ variant, asChild = false, className, type, ...props }: ButtonProps) {
  const classes = cn(buttonVariants({ variant }), className);
  if (asChild) {
    return <Slot.Root className={classes} {...props} />;
  }
  return <button type={type ?? "button"} className={classes} {...props} />;
}

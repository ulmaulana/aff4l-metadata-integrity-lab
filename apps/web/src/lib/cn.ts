import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/** The type-* utilities generated from the DESIGN.md typography tokens. */
const typographyTokens = [
  "display-xl",
  "display-lg",
  "display-md",
  "headline-lg",
  "headline-md",
  "body-md",
  "body-sm",
  "label-md",
  "label-sm",
  "code-md",
  "code-sm",
  "hash-lg",
] as const;

const twMerge = extendTailwindMerge<"design-type">({
  extend: {
    classGroups: {
      "design-type": [{ type: [...typographyTokens] }],
    },
  },
});

/** Joins class names and lets later Tailwind classes override earlier ones. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/** Pads a count to at least two digits for display sizes (DESIGN.md: 06, 17, 28). */
export function padCount(count: number): string {
  if (!Number.isInteger(count) || count < 0) {
    throw new RangeError(`A count must be a non-negative integer, got ${String(count)}`);
  }
  return String(count).padStart(2, "0");
}

export const MIB = 1024 * 1024;

/**
 * Formats a size in binary units with one decimal, as DESIGN.md asks: "4.2 MB".
 * `up` rounds up, so a size over a limit never prints as equal to the limit.
 */
export function formatSize(bytes: number, rounding: "nearest" | "up" = "nearest"): string {
  const tenths = (bytes / MIB) * 10;
  const value = (rounding === "up" ? Math.ceil(tenths) : Math.round(tenths)) / 10;
  return `${value.toFixed(1)} MB`;
}

/** Whole percentage without decimals, as DESIGN.md asks: "62%". */
export function formatPercent(part: number, whole: number): string {
  return `${String(whole <= 0 ? 0 : Math.floor((part / whole) * 100))}%`;
}

/** Formats a hex digest as lowercase groups of four characters. */
export function formatDigest(hex: string): string {
  return (hex.toLowerCase().match(/.{1,4}/g) ?? []).join(" ");
}

import { cn } from "../../lib/cn";
import { formatDigest } from "../../lib/format";
import {
  HASH_ALGORITHM_LABELS,
  countDifferingBits,
  digestBits,
  isDigestOf,
  type HashAlgorithm,
} from "../../lib/hash";

/** 16 dots per row, so one row is one four-character hex group. */
const COLUMNS = 16;
/** Distance between dot centres in px: a 7px dot plus a 3px gap. */
const PITCH = 10;
const ONE_RADIUS = 3.5; // 7px ink dot
const ZERO_RADIUS = 1.5; // 3px graphite dot
const CENTRE_RADIUS = 1; // ink centre of a differing bit

export interface DigestGridProps {
  /** Lowercase or uppercase hex digest. */
  digest: string;
  algorithm: HashAlgorithm;
  /** What the digest is, for example "Recomputed digest of information.turtle". */
  label: string;
  /**
   * Compare mode: the digest this grid is compared with. Bits that differ from it
   * are drawn as 7px signal dots with an ink centre, and the count is stated in text.
   */
  compareWith?: string;
  className?: string;
}

/**
 * A digest drawn one dot per bit: SHA-256 as 16 by 16, SHA-512 as 16 by 32.
 * The hex value is always repeated in Martian Mono below the grid.
 */
export function DigestGrid({ digest, algorithm, label, compareWith, className }: DigestGridProps) {
  if (!isDigestOf(digest, algorithm)) {
    throw new RangeError(`${label}: not a ${HASH_ALGORITHM_LABELS[algorithm]} hex digest`);
  }
  if (compareWith !== undefined && !isDigestOf(compareWith, algorithm)) {
    throw new RangeError(
      `${label}: comparison value is not a ${HASH_ALGORITHM_LABELS[algorithm]} hex digest`,
    );
  }

  const bits = digestBits(digest);
  const reference = compareWith === undefined ? null : digestBits(compareWith);
  const rows = bits.length / COLUMNS;
  const differing = compareWith === undefined ? null : countDifferingBits(digest, compareWith);
  const algorithmLabel = HASH_ALGORITHM_LABELS[algorithm];

  return (
    <figure className={cn("flex flex-col gap-sm", className)}>
      <svg
        role="img"
        aria-label={`${label}: ${algorithmLabel} digest drawn as a ${String(COLUMNS)} by ${String(rows)} grid of bits`}
        viewBox={`0 0 ${String(COLUMNS * PITCH)} ${String(rows * PITCH)}`}
        width={COLUMNS * PITCH}
        height={rows * PITCH}
        className="max-w-full shrink-0"
      >
        {bits.map((bit, index) => {
          const cx = (index % COLUMNS) * PITCH + PITCH / 2;
          const cy = Math.floor(index / COLUMNS) * PITCH + PITCH / 2;
          if (reference !== null && reference[index] !== bit) {
            return (
              <g key={index} data-bit="differs">
                <circle cx={cx} cy={cy} r={ONE_RADIUS} className="fill-tertiary" />
                <circle cx={cx} cy={cy} r={CENTRE_RADIUS} className="fill-primary" />
              </g>
            );
          }
          return bit === 1 ? (
            <circle
              key={index}
              data-bit="1"
              cx={cx}
              cy={cy}
              r={ONE_RADIUS}
              className="fill-primary"
            />
          ) : (
            <circle
              key={index}
              data-bit="0"
              cx={cx}
              cy={cy}
              r={ZERO_RADIUS}
              className="fill-graphite"
            />
          );
        })}
      </svg>
      <figcaption className="flex flex-col gap-xs">
        <span className="type-label-sm text-secondary">
          {label} · {algorithmLabel}
        </span>
        <code className="type-code-sm break-words text-primary">{formatDigest(digest)}</code>
        {differing === null ? null : (
          <span className="type-label-md text-primary">
            {differing === 0
              ? "Match: 0 differing bits"
              : `Mismatch: ${String(differing)} differing ${differing === 1 ? "bit" : "bits"}`}
          </span>
        )}
      </figcaption>
    </figure>
  );
}

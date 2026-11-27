import { useEffect } from "react";
import { cn } from "../../lib/cn";
import { padCount } from "../../lib/format";

export interface TonalNumeral {
  value: number;
  /** Lowercase unit label, for example "supported". */
  unit: string;
}

export interface TonalNumeralStackProps {
  /** Accessible name, for example "Coverage of the reference verifier". */
  label: string;
  /** Outlined graphite: the context count. */
  context: TonalNumeral;
  /** Solid graphite: the intermediate count. */
  middle: TonalNumeral;
  /** Solid ink: the figure the reader should act on. */
  verdict: TonalNumeral;
  className?: string;
}

let mountedStacks = 0;

const numeralSize = "type-display-lg lg:type-display-xl tabular-nums";

/**
 * Three stacked display counts that grow in presence from context to verdict.
 * DESIGN.md allows at most one per screen, and each count must also appear in
 * normal text elsewhere on the screen. The display-xl size starts at the lg
 * breakpoint so two-digit counts fit a 360px screen.
 */
export function TonalNumeralStack({
  label,
  context,
  middle,
  verdict,
  className,
}: TonalNumeralStackProps) {
  useEffect(() => {
    mountedStacks += 1;
    if (import.meta.env.DEV && mountedStacks > 1) {
      console.error("DESIGN.md allows at most one tonal numeral stack per screen.");
    }
    return () => {
      mountedStacks -= 1;
    };
  }, []);

  const tiers = [
    {
      numeral: context,
      tone: "text-transparent [-webkit-text-stroke:2px_var(--color-graphite)]",
      tier: "context",
    },
    { numeral: middle, tone: "text-graphite", tier: "middle" },
    { numeral: verdict, tone: "text-primary", tier: "verdict" },
  ] as const;

  // aria-label on a bare <dl> is not reliably announced; the labelled group is.
  return (
    <div role="group" aria-label={label} className={className}>
      <dl className="flex flex-col items-end">
        {tiers.map(({ numeral, tone, tier }) => (
          <div key={tier} data-tier={tier} className="flex items-start gap-xs">
            <dt className="order-2 pt-sm type-label-sm text-secondary">{numeral.unit}</dt>
            <dd className={cn("order-1", numeralSize, tone)}>{padCount(numeral.value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

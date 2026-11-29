import { Button } from "../ui/Button";

export interface PagerProps {
  /** Plural noun in sentence case, for example "Events". */
  noun: string;
  total: number;
  offset: number;
  limit: number;
  onOffsetChange: (offset: number) => void;
  /** True while the next page loads; the buttons wait. */
  pending?: boolean;
}

/** "Events 51–100 of 340" with buttons to the previous and next page. */
export function Pager({ noun, total, offset, limit, onOffsetChange, pending = false }: PagerProps) {
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);
  return (
    <div className="flex flex-wrap items-center justify-between gap-sm">
      <p aria-live="polite" className="type-label-sm text-secondary tabular-nums">
        {total === 0
          ? `No ${noun.toLowerCase()}`
          : `${noun} ${String(first)}–${String(last)} of ${String(total)}`}
      </p>
      <div className="flex flex-wrap gap-sm">
        <Button
          disabled={pending || offset === 0}
          onClick={() => {
            onOffsetChange(Math.max(0, offset - limit));
          }}
        >
          Show previous page
        </Button>
        <Button
          disabled={pending || offset + limit >= total}
          onClick={() => {
            onOffsetChange(offset + limit);
          }}
        >
          Show next page
        </Button>
      </div>
    </div>
  );
}

import { useId } from "react";
import type { ApplicabilityItemOut, CatalogEntryOut, MutationId } from "../../api/mutations";
import { cn } from "../../lib/cn";
import { protectionLabel, reasonSentence } from "./labels";

export interface CatalogPickerProps {
  entries: readonly CatalogEntryOut[];
  /** Applicability for the chosen source and profile; undefined while it loads. */
  applicability: readonly ApplicabilityItemOut[] | undefined;
  value: MutationId | null;
  onChange: (mutation: MutationId) => void;
  error?: string | undefined;
}

const rowBorders = "border-t border-b border-t-hairline-light border-b-hairline-dark";

/**
 * The catalog M1 to M12 as one radio group: each row names the element, the
 * protections that cover it under the profile and whether it applies to the
 * source, with the api's reason when it does not.
 */
export function CatalogPicker({
  entries,
  applicability,
  value,
  onChange,
  error,
}: CatalogPickerProps) {
  const name = useId();
  const errorId = `${name}-error`;
  const byMutation = new Map(applicability?.map((item) => [item.mutation, item]));

  return (
    <fieldset
      aria-describedby={error === undefined ? undefined : errorId}
      aria-invalid={error === undefined ? undefined : true}
      className="flex min-w-0 flex-col gap-sm"
    >
      <legend className="pb-sm type-headline-md text-primary">Mutation</legend>
      {error === undefined ? null : (
        <p id={errorId} className="type-body-sm text-primary">
          {error}
        </p>
      )}
      <ul className="flex min-w-0 flex-col">
        {entries.map((entry) => {
          const item = byMutation.get(entry.id);
          const applicable = item?.applicable ?? applicability === undefined;
          const disabled = applicability !== undefined && item?.applicable !== true;
          const checked = value === entry.id;
          const detailId = `${name}-${entry.id}`;
          const titleId = `${detailId}-title`;
          return (
            <li key={entry.id} className={rowBorders}>
              <label
                className={cn(
                  "flex min-h-11 min-w-0 items-start gap-md px-sm py-sm",
                  disabled ? "cursor-not-allowed" : "cursor-pointer hover:bg-hairline-light",
                  checked && "bg-on-primary",
                )}
              >
                <input
                  type="radio"
                  name={name}
                  value={entry.id}
                  checked={checked}
                  disabled={disabled}
                  aria-labelledby={titleId}
                  aria-describedby={detailId}
                  onChange={() => {
                    onChange(entry.id);
                  }}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="flex min-w-0 flex-col gap-xs">
                  <span id={titleId} className="flex flex-wrap items-baseline gap-x-sm">
                    <span className="type-label-md text-primary">{entry.id}</span>{" "}
                    <span
                      className={cn("type-body-md", disabled ? "text-secondary" : "text-primary")}
                    >
                      {entry.title}
                    </span>
                  </span>
                  <span id={detailId} className="flex min-w-0 flex-col gap-xs">
                    <span className="type-code-sm break-words text-secondary">
                      {entry.elements.length === 0
                        ? "No element changes"
                        : entry.elements.join(", ")}
                    </span>
                    <span className="type-body-sm text-secondary">
                      {entry.baseline
                        ? "Baseline: records a verdict, not counted in coverage."
                        : entry.covering.length === 0
                          ? "Covered by: no protection under this profile."
                          : `Covered by: ${entry.covering.map(protectionLabel).join("; ")}.`}
                    </span>
                    {applicability === undefined ? null : applicable ? (
                      <span className="type-body-sm text-secondary">
                        Applies to this container.
                      </span>
                    ) : (
                      <span className="type-body-sm text-primary">
                        Not applicable: {reasonSentence(item?.reason ?? null)}
                      </span>
                    )}
                  </span>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}

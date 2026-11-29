import { useId } from "react";
import type { VerifierOut } from "../../api/mutations";
import { cn } from "../../lib/cn";
import { verifierModeDescription } from "./labels";

export interface VerifierPickerProps {
  verifiers: readonly VerifierOut[];
  selected: ReadonlySet<string>;
  onChange: (selected: ReadonlySet<string>) => void;
  error?: string | undefined;
}

/** The verifiers that get one run each; how each one runs is stated next to it. */
export function VerifierPicker({ verifiers, selected, onChange, error }: VerifierPickerProps) {
  const id = useId();
  return (
    <fieldset
      aria-describedby={error === undefined ? undefined : `${id}-error`}
      aria-invalid={error === undefined ? undefined : true}
      className="flex min-w-0 flex-col gap-sm"
    >
      <legend className="pb-sm type-headline-md text-primary">Verifiers</legend>
      {error === undefined ? null : (
        <p id={`${id}-error`} className="type-body-sm text-primary">
          {error}
        </p>
      )}
      <ul className="flex min-w-0 flex-col">
        {verifiers.map((verifier) => {
          const checked = selected.has(verifier.key);
          return (
            <li
              key={verifier.key}
              className="border-t border-b border-t-hairline-light border-b-hairline-dark"
            >
              <label
                className={cn(
                  "flex min-h-11 min-w-0 cursor-pointer items-start gap-md px-sm py-sm hover:bg-hairline-light",
                  checked && "bg-on-primary",
                )}
              >
                <input
                  type="checkbox"
                  value={verifier.key}
                  checked={checked}
                  aria-labelledby={`${id}-${verifier.key}-name`}
                  aria-describedby={`${id}-${verifier.key}`}
                  onChange={(event) => {
                    const next = new Set(selected);
                    if (event.currentTarget.checked) next.add(verifier.key);
                    else next.delete(verifier.key);
                    onChange(next);
                  }}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="flex min-w-0 flex-col gap-xs">
                  <span id={`${id}-${verifier.key}-name`} className="type-label-md text-primary">
                    {verifier.display_name}{" "}
                    <span className="type-code-sm text-secondary">{verifier.version}</span>
                  </span>
                  <span id={`${id}-${verifier.key}`} className="flex flex-col gap-xs">
                    <span className="type-body-sm text-secondary">
                      {verifierModeDescription(verifier)}
                    </span>
                    {verifier.capability_confirmed ? null : (
                      <span className="type-body-sm text-primary">
                        Capability unconfirmed: the capability table comes from{" "}
                        <code className="type-code-sm break-all">{verifier.capability_source}</code>
                        , not from a direct test.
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

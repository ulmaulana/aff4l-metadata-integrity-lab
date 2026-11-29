import { useId } from "react";
import { needsSignIn } from "../../api/runs";
import { useEditableFields, type FieldOut } from "../../api/mutations";
import { cn } from "../../lib/cn";
import { errorText } from "../runs/run-format";
import { ErrorState, LoadingState } from "../ui/states";

export interface FieldPickerProps {
  containerId: number;
  /** The Turtle member whose literals are listed, for example information.turtle.2. */
  member: string;
  value: number | null;
  onChange: (field: FieldOut) => void;
  error?: string | undefined;
}

function literalType(field: FieldOut): string | null {
  if (field.language !== null) return `@${field.language}`;
  if (field.datatype !== null) return field.datatype;
  return null;
}

/**
 * The literals of one Turtle member that a value-editing mutation can target
 * (GET /api/containers/{id}/fields): subject, predicate and current value in
 * Martian Mono, one radio per literal.
 */
export function FieldPicker({ containerId, member, value, onChange, error }: FieldPickerProps) {
  const name = useId();
  const fields = useEditableFields(containerId, member);

  if (fields.isPending)
    return <LoadingState label={`Loading the fields of ${member}`} className="py-md" />;
  if (fields.isError) {
    return (
      <ErrorState
        step={`Loading the fields of ${member}`}
        detail={needsSignIn(fields.error) ? "Sign in to list the fields." : errorText(fields.error)}
        retryLabel="Load fields again"
        onRetry={() => {
          void fields.refetch();
        }}
        className="py-md"
      />
    );
  }

  return (
    <fieldset
      aria-describedby={error === undefined ? undefined : `${name}-error`}
      aria-invalid={error === undefined ? undefined : true}
      className="flex min-w-0 flex-col gap-sm"
    >
      <legend className="pb-sm type-label-md text-secondary">
        Field in <code className="type-code-sm text-primary">{member}</code>
      </legend>
      {error === undefined ? null : (
        <p id={`${name}-error`} className="type-body-sm text-primary">
          {error}
        </p>
      )}
      {fields.data.fields.length === 0 ? (
        <p className="type-body-sm text-primary">{member} has no literal to edit.</p>
      ) : (
        <div
          role="region"
          aria-label={`Fields of ${member}`}
          tabIndex={0}
          className="max-h-96 min-w-0 overflow-y-auto bg-on-primary"
        >
          <ul className="flex min-w-0 flex-col">
            {fields.data.fields.map((field) => {
              const checked = value === field.index;
              const type = literalType(field);
              return (
                <li key={field.index} className="border-b border-b-hairline-dark last:border-b-0">
                  <label
                    className={cn(
                      "flex min-w-0 cursor-pointer items-start gap-md px-sm py-sm hover:bg-hairline-light",
                      checked && "bg-neutral",
                    )}
                  >
                    <input
                      type="radio"
                      name={name}
                      value={String(field.index)}
                      checked={checked}
                      onChange={() => {
                        onChange(field);
                      }}
                      className="mt-0.5 size-4 shrink-0 accent-primary"
                    />
                    <span className="grid min-w-0 flex-1 grid-cols-1 gap-xs type-code-sm text-primary sm:grid-cols-[max-content_1fr] sm:gap-x-md">
                      <span className="text-secondary">subject</span>
                      <span className="break-all">{field.subject ?? "(no subject)"}</span>
                      <span className="text-secondary">predicate</span>
                      <span className="break-all">{field.predicate}</span>
                      <span className="text-secondary">value</span>
                      <span className="break-all whitespace-pre-wrap">
                        {field.value === "" ? "(empty)" : field.value}
                        {type === null ? null : <span className="text-secondary"> {type}</span>}
                      </span>
                      <span className="text-secondary">at</span>
                      <span>
                        line {String(field.line)}, column {String(field.column)} · {field.kind}
                      </span>
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </fieldset>
  );
}

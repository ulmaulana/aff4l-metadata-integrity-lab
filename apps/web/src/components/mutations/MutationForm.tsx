import { useId, useMemo, useState, type SubmitEvent } from "react";
import {
  DIGEST_EDIT,
  EVIDENCE_EDIT,
  MAX_VERIFIERS,
  NEW_VALUE_MAX_LENGTH,
  fieldMember,
  useApplicability,
  useCreateMutation,
  type ContainerOut,
  type MutationCreate,
  type MutationCreated,
  type MutationId,
  type ProfileOut,
  type VerifierOut,
} from "../../api/mutations";
import { ApiError, MissingCsrfTokenError } from "../../api/client";
import { activeRunCount, useMutationCatalog, type RunSetOut } from "../../api/run-sets";
import { formatDigest } from "../../lib/format";
import { DIGEST_HEX_LENGTH, HASH_ALGORITHM_LABELS, type HashAlgorithm } from "../../lib/hash";
import { Fact } from "../runs/fields";
import { SIGNATURE_FORM_LABELS } from "../run-sets/profile";
import { errorText } from "../runs/run-format";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { SelectField } from "../ui/SelectField";
import { ErrorState, LoadingState } from "../ui/states";
import { CatalogPicker } from "./CatalogPicker";
import { FieldPicker } from "./FieldPicker";
import { reasonSentence } from "./labels";
import { VerifierPicker } from "./VerifierPicker";

interface Problems {
  mutation?: string;
  field?: string;
  newValue?: string;
  digest?: string;
  offset?: string;
  xorMask?: string;
  verifiers?: string;
}

/** The verifiers chosen until the user changes the choice: the ones that run in the service. */
function defaultVerifiers(verifiers: readonly VerifierOut[]): ReadonlySet<string> {
  return new Set(
    verifiers
      .filter((verifier) => verifier.mode === "automated" && verifier.runs_in_service)
      .map((verifier) => verifier.key),
  );
}

/** Reads an optional whole number; null when empty, NaN when it is not a whole number. */
function optionalInteger(text: string): number | null {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  return /^\d{1,15}$/.test(trimmed) ? Number(trimmed) : Number.NaN;
}

function isHexDigest(value: string, algorithm: HashAlgorithm): boolean {
  return new RegExp(`^[0-9a-f]{${String(DIGEST_HEX_LENGTH[algorithm])}}$`).test(value);
}

/** Field-level messages from an `invalid_request` answer, by field name. */
function fieldErrors(error: unknown): Partial<Record<string, string>> {
  if (!(error instanceof ApiError) || !Array.isArray(error.details)) return {};
  const found: Partial<Record<string, string>> = {};
  for (const item of error.details) {
    const location = item.location;
    const message = item.message;
    if (!Array.isArray(location) || typeof message !== "string") continue;
    const field: unknown = (location as unknown[]).at(-1);
    if (typeof field === "string") found[field] = message;
  }
  return found;
}

export interface MutationFormProps {
  containers: readonly ContainerOut[];
  verifiers: readonly VerifierOut[];
  runSets: readonly RunSetOut[];
  hashAlgorithm: HashAlgorithm;
  onCreated: (created: MutationCreated) => void;
}

/**
 * The mutation lab (PRD F5): source, mutation, its parameters and verifiers,
 * then "Run mutation", the one primary button on the page.
 */
export function MutationForm({
  containers,
  verifiers,
  runSets,
  hashAlgorithm,
  onCreated,
}: MutationFormProps) {
  const formId = useId();
  const [sourceId, setSourceId] = useState<number | null>(null);
  const [mutation, setMutation] = useState<MutationId | null>(null);
  const [fieldIndex, setFieldIndex] = useState<number | null>(null);
  const [newValue, setNewValue] = useState("");
  const [digest, setDigest] = useState("");
  const [offset, setOffset] = useState("");
  const [xorMask, setXorMask] = useState("");
  const [chosenVerifiers, setChosenVerifiers] = useState<ReadonlySet<string> | null>(null);
  const [runSetId, setRunSetId] = useState<number | null>(null);
  const [problems, setProblems] = useState<Problems>({});
  const create = useCreateMutation();

  const source = containers.find((item) => item.id === sourceId) ?? containers[0] ?? null;
  const profile: ProfileOut = {
    hash_algorithm: hashAlgorithm,
    signature_form: source?.signature_form ?? "cms",
  };
  const catalog = useMutationCatalog(profile);
  const applicability = useApplicability(source?.id ?? null, profile);
  const selectedVerifiers = chosenVerifiers ?? defaultVerifiers(verifiers);
  const entry = catalog.data?.entries.find((item) => item.id === mutation);
  const member = entry === undefined ? null : fieldMember(entry);
  const applicableItem = applicability.data?.items.find((item) => item.mutation === mutation);
  const apiFieldErrors = useMemo(() => fieldErrors(create.error), [create.error]);
  const ownRunSets = runSets.filter((runSet) => !runSet.is_demo);

  const resetParameters = () => {
    setFieldIndex(null);
    setNewValue("");
    setDigest("");
    setOffset("");
    setXorMask("");
  };

  const validate = (): Problems => {
    const found: Problems = {};
    if (mutation === null) found.mutation = "Choose a mutation.";
    else if (applicableItem !== undefined && !applicableItem.applicable) {
      found.mutation = `${mutation} does not apply to this container: ${reasonSentence(applicableItem.reason)}`;
    }
    if (member !== null) {
      if (fieldIndex === null) found.field = "Choose the field to edit.";
      if (newValue.length > NEW_VALUE_MAX_LENGTH) {
        found.newValue = `The new value is longer than ${String(NEW_VALUE_MAX_LENGTH)} characters.`;
      }
    }
    if (
      mutation === DIGEST_EDIT &&
      digest.trim() !== "" &&
      !isHexDigest(digest.trim(), hashAlgorithm)
    ) {
      found.digest = `Enter ${String(DIGEST_HEX_LENGTH[hashAlgorithm])} lowercase hex characters, or leave the field empty.`;
    }
    if (mutation === EVIDENCE_EDIT) {
      const offsetValue = optionalInteger(offset);
      if (offsetValue !== null && !Number.isSafeInteger(offsetValue)) {
        found.offset = "Enter a whole number of 0 or more, or leave the field empty.";
      }
      const maskValue = optionalInteger(xorMask);
      if (
        maskValue !== null &&
        !(Number.isInteger(maskValue) && maskValue >= 1 && maskValue <= 255)
      ) {
        found.xorMask = "Enter a whole number from 1 to 255, or leave the field empty.";
      }
    }
    if (selectedVerifiers.size === 0) found.verifiers = "Choose at least one verifier.";
    if (selectedVerifiers.size > MAX_VERIFIERS) {
      found.verifiers = `Choose at most ${String(MAX_VERIFIERS)} verifiers.`;
    }
    return found;
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = validate();
    setProblems(found);
    if (Object.keys(found).length > 0 || source === null || mutation === null) return;
    const body: MutationCreate = {
      source_container_id: source.id,
      mutation,
      hash_algorithm: profile.hash_algorithm,
      signature_form: profile.signature_form,
      verifiers: verifiers
        .filter((item) => selectedVerifiers.has(item.key))
        .map((item) => item.key),
    };
    if (runSetId !== null) body.run_set_id = runSetId;
    if (member !== null && fieldIndex !== null) {
      body.field_index = fieldIndex;
      if (mutation === "M3" || mutation === "M4") body.member = member;
      if (newValue !== "") body.new_value = newValue;
    }
    if (mutation === DIGEST_EDIT) {
      body.algorithm = profile.hash_algorithm;
      if (digest.trim() !== "") body.new_value = digest.trim();
    }
    if (mutation === EVIDENCE_EDIT) {
      const offsetValue = optionalInteger(offset);
      const maskValue = optionalInteger(xorMask);
      if (offsetValue !== null) body.offset = offsetValue;
      if (maskValue !== null) body.xor_mask = maskValue;
    }
    create.mutate(body, { onSuccess: onCreated });
  };

  const submitError = create.isError
    ? create.error instanceof MissingCsrfTokenError
      ? "Sign in to run mutations."
      : errorText(create.error)
    : null;

  return (
    <form
      noValidate
      aria-describedby={submitError === null ? undefined : `${formId}-error`}
      onSubmit={onSubmit}
      className="flex min-w-0 flex-col gap-lg"
    >
      <section className="flex min-w-0 flex-col gap-md">
        <SelectField
          label="Source container"
          options={containers.map((container) => ({
            value: String(container.id),
            label: `${container.display_name} (${container.origin}, ${
              container.signature_form === null
                ? "unsigned"
                : SIGNATURE_FORM_LABELS[container.signature_form]
            })`,
          }))}
          value={source === null ? "" : String(source.id)}
          className="w-full max-w-[72ch]"
          onChange={(event) => {
            setSourceId(Number(event.currentTarget.value));
            resetParameters();
          }}
        />
        {source === null ? null : (
          <dl className="grid grid-cols-1 gap-md sm:grid-cols-3">
            <Fact label="Container digest" mono className="sm:col-span-3">
              {formatDigest(source.digest)}
            </Fact>
            <Fact label="Hash algorithm (page header)">
              {HASH_ALGORITHM_LABELS[profile.hash_algorithm]}
            </Fact>
            <Fact label="Signature form (source)">
              {source.signature_form === null
                ? `Unsigned; the profile uses ${SIGNATURE_FORM_LABELS[profile.signature_form]}`
                : SIGNATURE_FORM_LABELS[source.signature_form]}
            </Fact>
            <Fact label="Container id" mono>
              {String(source.id)}
            </Fact>
          </dl>
        )}
      </section>

      {catalog.isPending ? (
        <LoadingState label="Loading the mutation catalog" />
      ) : catalog.isError ? (
        <ErrorState
          step="Loading the mutation catalog"
          detail={errorText(catalog.error)}
          retryLabel="Load catalog again"
          onRetry={() => {
            void catalog.refetch();
          }}
        />
      ) : (
        <>
          {applicability.isError ? (
            <ErrorState
              step="Checking which mutations apply"
              detail={errorText(applicability.error)}
              retryLabel="Check again"
              onRetry={() => {
                void applicability.refetch();
              }}
              className="py-md"
            />
          ) : applicability.isPending && source !== null ? (
            <LoadingState
              label="Checking which mutations apply to this container"
              className="py-md"
            />
          ) : null}
          <CatalogPicker
            entries={catalog.data.entries}
            applicability={applicability.data?.items}
            value={mutation}
            error={problems.mutation}
            onChange={(next) => {
              setMutation(next);
              resetParameters();
              setProblems((current) => ({ ...current, mutation: undefined }));
            }}
          />
        </>
      )}

      {entry === undefined ? null : (
        <section aria-label={`Parameters of ${entry.id}`} className="flex min-w-0 flex-col gap-md">
          <h2 className="type-headline-md text-primary">
            {entry.id} {entry.title}
          </h2>
          {member !== null && source !== null ? (
            <>
              <FieldPicker
                containerId={source.id}
                member={member}
                value={fieldIndex}
                error={problems.field}
                onChange={(field) => {
                  setFieldIndex(field.index);
                  setProblems((current) => ({ ...current, field: undefined }));
                }}
              />
              <InputField
                label="New value"
                value={newValue}
                maxLength={NEW_VALUE_MAX_LENGTH}
                autoComplete="off"
                spellCheck={false}
                hint='Leave empty to append " (mutated)" to the current value.'
                {...((problems.newValue ?? apiFieldErrors.new_value) === undefined
                  ? {}
                  : { error: problems.newValue ?? apiFieldErrors.new_value })}
                className="w-full max-w-[72ch]"
                onChange={(event) => {
                  setNewValue(event.currentTarget.value);
                }}
              />
            </>
          ) : null}
          {entry.id === DIGEST_EDIT ? (
            <InputField
              label={`New ${HASH_ALGORITHM_LABELS[hashAlgorithm]} digest`}
              value={digest}
              autoComplete="off"
              spellCheck={false}
              maxLength={DIGEST_HEX_LENGTH[hashAlgorithm]}
              hint={`Edits the ${HASH_ALGORITHM_LABELS[hashAlgorithm]} digest of information.turtle recorded in information.turtle.hashes. ${String(DIGEST_HEX_LENGTH[hashAlgorithm])} lowercase hex characters; leave empty to flip the last bit of the recorded digest.`}
              {...(problems.digest === undefined ? {} : { error: problems.digest })}
              className="w-full max-w-[72ch]"
              onChange={(event) => {
                setDigest(event.currentTarget.value);
              }}
            />
          ) : null}
          {entry.id === EVIDENCE_EDIT ? (
            <div className="flex min-w-0 flex-col gap-md">
              <p className="type-body-sm text-secondary">
                Edits one byte of the first evidence member: the byte at the offset is combined with
                the XOR mask.
              </p>
              <div className="grid grid-cols-1 gap-md sm:grid-cols-2">
                <InputField
                  label="Byte offset"
                  inputMode="numeric"
                  value={offset}
                  autoComplete="off"
                  hint="A whole number from 0; leave empty for 0."
                  {...((problems.offset ?? apiFieldErrors.offset) === undefined
                    ? {}
                    : { error: problems.offset ?? apiFieldErrors.offset })}
                  onChange={(event) => {
                    setOffset(event.currentTarget.value);
                  }}
                />
                <InputField
                  label="XOR mask"
                  inputMode="numeric"
                  value={xorMask}
                  autoComplete="off"
                  hint="A whole number from 1 to 255; leave empty for 1."
                  {...((problems.xorMask ?? apiFieldErrors.xor_mask) === undefined
                    ? {}
                    : { error: problems.xorMask ?? apiFieldErrors.xor_mask })}
                  onChange={(event) => {
                    setXorMask(event.currentTarget.value);
                  }}
                />
              </div>
            </div>
          ) : null}
          {member === null && entry.id !== DIGEST_EDIT && entry.id !== EVIDENCE_EDIT ? (
            <p className="type-body-sm text-secondary">This mutation has no value to choose.</p>
          ) : null}
        </section>
      )}

      <VerifierPicker
        verifiers={verifiers}
        selected={selectedVerifiers}
        error={problems.verifiers}
        onChange={(next) => {
          setChosenVerifiers(next);
          setProblems((current) => ({ ...current, verifiers: undefined }));
        }}
      />

      {ownRunSets.length === 0 ? null : (
        <SelectField
          label="Run set"
          options={[
            { value: "", label: "No run set" },
            ...ownRunSets.map((runSet) => ({
              value: String(runSet.id),
              label:
                activeRunCount(runSet) > 0
                  ? `${runSet.name} (${String(activeRunCount(runSet))} queued)`
                  : runSet.name,
            })),
          ]}
          value={runSetId === null ? "" : String(runSetId)}
          hint="Optional. Runs in a run set are processed while a page that shows it is open; other runs wait for the minute schedule."
          className="w-full max-w-[72ch]"
          onChange={(event) => {
            const value = event.currentTarget.value;
            setRunSetId(value === "" ? null : Number(value));
          }}
        />
      )}

      <div className="flex flex-col items-start gap-sm">
        <Button type="submit" variant="primary" disabled={create.isPending}>
          Run mutation
        </Button>
        <div role="status" className="type-body-sm text-primary">
          {create.isPending ? "Creating the mutated container and its runs" : null}
        </div>
        {submitError === null ? null : (
          <div id={`${formId}-error`} role="alert" className="flex flex-col gap-xs">
            <p className="type-headline-md text-primary">The mutation did not run.</p>
            <p className="type-body-md text-secondary">{submitError}</p>
          </div>
        )}
      </div>
    </form>
  );
}

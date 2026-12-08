import { useId, useState, type ReactNode, type SubmitEvent } from "react";
import { Link } from "react-router";
import { ApiError, describeApiError } from "../../api/client";
import {
  useCreateRunSet,
  useMutationCatalog,
  useSourceContainers,
  useVerifiers,
  type ContainerOut,
  type Profile,
  type RunSetCreate,
  type RunSetOut,
  type VerifierOut,
} from "../../api/run-sets";
import type { MutationId, SignatureForm } from "../../api/types";
import { HASH_ALGORITHMS } from "../../lib/hash";
import { formatTimestamp } from "../../lib/time";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { SelectField } from "../ui/SelectField";
import { ErrorState, LoadingState } from "../ui/states";
import { Checkbox } from "./Checkbox";
import { SIGNATURE_FORMS, SIGNATURE_FORM_LABELS, profileLabel } from "./profile";

/** The catalog of PRD F5, in order; titles come from the API's catalog. */
export const MUTATION_IDS: readonly MutationId[] = [
  "M1",
  "M2",
  "M3",
  "M4",
  "M5",
  "M6",
  "M7",
  "M8",
  "M9",
  "M10",
  "M11",
  "M12",
];

const NAME_LIMIT = 120;
const TITLE_PROFILE: Profile = { hash_algorithm: "sha256", signature_form: "cms" };

const profileKey = (profile: Profile) => `${profile.hash_algorithm}:${profile.signature_form}`;

/** Every profile, grouped by signature form. */
const ALL_PROFILES: readonly Profile[] = SIGNATURE_FORMS.flatMap((signature_form) =>
  HASH_ALGORITHMS.map((hash_algorithm) => ({ hash_algorithm, signature_form })),
);

export function verifierDescription(verifier: VerifierOut): string {
  let mode: string;
  if (verifier.mode === "manual")
    mode = "Manual: you record the verdict for each run on the Runs page.";
  else if (verifier.runs_in_service) mode = "Automated: runs in the service.";
  else mode = "Automated outside the service: its manifests are made with the CLI and imported.";
  return verifier.capability_confirmed ? mode : `${mode} Capability table unconfirmed.`;
}

function containerLabel(container: ContainerOut): string {
  return `${container.display_name} (container ${String(container.id)}, ${container.origin}, ${formatTimestamp(container.created_at)})`;
}

/** The location of a validation message, without the "body" prefix: "name", "sources.0". */
function fieldPath(location: unknown): string {
  if (!Array.isArray(location)) return "request";
  const parts = location.map(String).filter((part) => part !== "body");
  return parts.length === 0 ? "request" : parts.join(".");
}

/** The API's message, followed by each field it named (422 invalid_request). */
function ApiProblem({ error }: { error: unknown }) {
  const details = error instanceof ApiError && Array.isArray(error.details) ? error.details : [];
  return (
    <div role="alert" className="flex flex-col gap-xs">
      <p className="type-body-md text-primary">
        Creating the run set failed. {describeApiError(error)}
      </p>
      {details.length === 0 ? null : (
        <ul className="flex flex-col gap-xs">
          {details.map((detail, index) => (
            <li key={index} className="type-body-sm text-primary">
              <code className="type-code-sm">{fieldPath(detail.location)}</code>:{" "}
              {typeof detail.message === "string" ? detail.message : "invalid"}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

interface Problems {
  name?: string;
  sources?: string;
  profiles?: string;
  mutations?: string;
  verifiers?: string;
}

function Group({
  legend,
  error,
  children,
  hint,
}: {
  legend: string;
  error: string | undefined;
  hint?: ReactNode;
  children: ReactNode;
}) {
  const errorId = useId();
  return (
    <fieldset
      aria-describedby={error === undefined ? undefined : errorId}
      className="flex min-w-0 flex-col gap-xs"
    >
      <legend className="pb-xs type-label-md text-secondary">{legend}</legend>
      {hint === undefined ? null : <p className="type-body-sm text-secondary">{hint}</p>}
      {children}
      {error === undefined ? null : (
        <p id={errorId} className="type-body-sm text-primary">
          {error}
        </p>
      )}
    </fieldset>
  );
}

export interface CreateRunSetFormProps {
  onCreated: (runSet: RunSetOut) => void;
}

/**
 * Creates a run set (PRD F8): one source container per signature form, the
 * profiles to measure, mutations M1 to M12 and the verifiers. The API mutates
 * each source and queues one run per mutation and verifier.
 */
export function CreateRunSetForm({ onCreated }: CreateRunSetFormProps) {
  const headingId = useId();
  const containers = useSourceContainers();
  const verifiers = useVerifiers();
  const catalog = useMutationCatalog(TITLE_PROFILE);
  const create = useCreateRunSet();

  const [name, setName] = useState("");
  const [sources, setSources] = useState<Record<SignatureForm, string>>({ cms: "", raw: "" });
  const [excludedProfiles, setExcludedProfiles] = useState<ReadonlySet<string>>(new Set());
  const [mutations, setMutations] = useState<ReadonlySet<MutationId>>(new Set(MUTATION_IDS));
  const [chosenVerifiers, setChosenVerifiers] = useState<ReadonlySet<string> | null>(null);
  const [problems, setProblems] = useState<Problems>({});

  const titles = new Map((catalog.data?.entries ?? []).map((entry) => [entry.id, entry.title]));
  const signed = (containers.data?.items ?? []).filter((item) => item.origin !== "mutated");
  const byForm = (form: SignatureForm) => signed.filter((item) => item.signature_form === form);
  const verifierList = verifiers.data?.verifiers ?? [];
  const selectedVerifiers =
    chosenVerifiers ??
    new Set(verifierList.filter((item) => item.runs_in_service).map((item) => item.key));
  const selectedProfiles = ALL_PROFILES.filter(
    (profile) =>
      sources[profile.signature_form] !== "" && !excludedProfiles.has(profileKey(profile)),
  );

  const toggle = <T,>(set: ReadonlySet<T>, value: T, on: boolean): Set<T> => {
    const next = new Set(set);
    if (on) next.add(value);
    else next.delete(value);
    return next;
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found: Problems = {};
    const trimmed = name.trim();
    if (trimmed === "") found.name = "Name the run set.";
    const chosenSources = SIGNATURE_FORMS.filter((form) => sources[form] !== "");
    if (chosenSources.length === 0) found.sources = "Choose at least one source container.";
    else if (selectedProfiles.length === 0) found.profiles = "Choose at least one profile.";
    if (mutations.size === 0) found.mutations = "Choose at least one mutation.";
    if (selectedVerifiers.size === 0) found.verifiers = "Choose at least one verifier.";
    setProblems(found);
    if (Object.keys(found).length > 0) return;

    const body: RunSetCreate = {
      name: trimmed,
      sources: chosenSources.map((form) => ({
        signature_form: form,
        container_id: Number(sources[form]),
      })),
      profiles: selectedProfiles,
      mutations: MUTATION_IDS.filter((id) => mutations.has(id)),
      verifiers: verifierList.map((item) => item.key).filter((key) => selectedVerifiers.has(key)),
    };
    create.mutate(body, { onSuccess: onCreated });
  };

  const problemList = [
    problems.name,
    problems.sources,
    problems.profiles,
    problems.mutations,
    problems.verifiers,
  ].filter((value): value is string => value !== undefined);

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-md">
      <h2 id={headingId} className="type-headline-md text-primary">
        Create run set
      </h2>
      <p className="max-w-[72ch] type-body-md text-secondary">
        Each source is mutated with every chosen mutation under each chosen profile, and each
        verifier runs once on each mutated container. Mutations that do not apply to a source are
        skipped and listed with the run set.
      </p>
      <form noValidate onSubmit={onSubmit} className="flex max-w-192 flex-col gap-lg">
        {problemList.length === 0 ? null : (
          <div role="alert" className="flex flex-col gap-xs">
            <p className="type-body-md text-primary">The run set was not created:</p>
            <ul className="flex flex-col gap-xs">
              {problemList.map((problem) => (
                <li key={problem} className="type-body-sm text-primary">
                  {problem}
                </li>
              ))}
            </ul>
          </div>
        )}

        <InputField
          label="Run set name"
          value={name}
          maxLength={NAME_LIMIT}
          autoComplete="off"
          hint={`At most ${String(NAME_LIMIT)} characters.`}
          {...(problems.name === undefined ? {} : { error: problems.name })}
          className="max-w-96"
          onChange={(event) => {
            setName(event.currentTarget.value);
          }}
        />

        <Group
          legend="Sources"
          error={problems.sources}
          hint="One container per signature form, signed in that form. Build or upload containers on the Containers page."
        >
          {containers.isPending ? (
            <LoadingState label="Loading your containers." className="py-sm" />
          ) : null}
          {containers.isError ? (
            <ErrorState
              step="Loading your containers"
              detail={describeApiError(containers.error)}
              retryLabel="Reload containers"
              onRetry={() => {
                void containers.refetch();
              }}
              className="py-sm"
            />
          ) : null}
          {containers.data !== undefined && signed.every((item) => item.signature_form === null) ? (
            <p className="type-body-md text-primary">
              No signed containers yet.{" "}
              <Link to="/containers" className="underline underline-offset-2">
                Build a signed container
              </Link>{" "}
              to use it as a source.
            </p>
          ) : null}
          {containers.data === undefined ? null : (
            <div className="grid gap-md sm:grid-cols-2">
              {SIGNATURE_FORMS.map((form) => (
                <SelectField
                  key={form}
                  label={`${SIGNATURE_FORM_LABELS[form]} source`}
                  value={sources[form]}
                  options={[
                    { value: "", label: "None" },
                    ...byForm(form).map((item) => ({
                      value: String(item.id),
                      label: containerLabel(item),
                    })),
                  ]}
                  onChange={(event) => {
                    const value = event.currentTarget.value;
                    setSources((current) => ({ ...current, [form]: value }));
                  }}
                />
              ))}
            </div>
          )}
        </Group>

        <Group legend="Profiles" error={problems.profiles}>
          <div className="grid sm:grid-cols-2">
            {ALL_PROFILES.map((profile) => {
              const key = profileKey(profile);
              const available = sources[profile.signature_form] !== "";
              return (
                <Checkbox
                  key={key}
                  label={profileLabel(profile)}
                  checked={available && !excludedProfiles.has(key)}
                  disabled={!available}
                  {...(available
                    ? {}
                    : {
                        description: `Choose a ${SIGNATURE_FORM_LABELS[profile.signature_form]} source first.`,
                      })}
                  onChange={(event) => {
                    const on = event.currentTarget.checked;
                    setExcludedProfiles((current) => toggle(current, key, !on));
                  }}
                />
              );
            })}
          </div>
        </Group>

        <Group
          legend="Mutations"
          error={problems.mutations}
          hint={
            mutations.has("M12")
              ? "M12 is the baseline: a verifier's runs count only when it reports the unchanged container as Valid."
              : "Without M12 no verifier's runs count: coverage needs a Valid baseline."
          }
        >
          <div className="grid sm:grid-cols-2">
            {MUTATION_IDS.map((id) => (
              <Checkbox
                key={id}
                label={titles.has(id) ? `${id} · ${titles.get(id) ?? ""}` : id}
                checked={mutations.has(id)}
                onChange={(event) => {
                  const on = event.currentTarget.checked;
                  setMutations((current) => toggle(current, id, on));
                }}
              />
            ))}
          </div>
        </Group>

        <Group legend="Verifiers" error={problems.verifiers}>
          {verifiers.isPending ? (
            <LoadingState label="Loading the verifiers." className="py-sm" />
          ) : null}
          {verifiers.isError ? (
            <ErrorState
              step="Loading the verifiers"
              detail={describeApiError(verifiers.error)}
              retryLabel="Reload verifiers"
              onRetry={() => {
                void verifiers.refetch();
              }}
              className="py-sm"
            />
          ) : null}
          {verifierList.map((verifier) => (
            <Checkbox
              key={verifier.key}
              label={`${verifier.display_name} ${verifier.version}`}
              description={verifierDescription(verifier)}
              checked={selectedVerifiers.has(verifier.key)}
              onChange={(event) => {
                const on = event.currentTarget.checked;
                setChosenVerifiers(toggle(selectedVerifiers, verifier.key, on));
              }}
            />
          ))}
        </Group>

        <div className="flex flex-col items-start gap-sm">
          <Button type="submit" variant="primary" disabled={create.isPending}>
            Create run set
          </Button>
          <p role="status" className="type-body-sm text-secondary">
            {create.isPending
              ? "Creating the run set: mutating each source and queueing its runs."
              : null}
          </p>
          {create.isError ? <ApiProblem error={create.error} /> : null}
        </div>
      </form>
    </section>
  );
}

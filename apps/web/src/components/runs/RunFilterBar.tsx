import type { VerifierOut } from "../../api/mutations";
import type { RunSetOut } from "../../api/run-sets";
import type { MutationId, RunFilters } from "../../api/runs";
import { cn } from "../../lib/cn";
import {
  BASELINE_VERDICTS,
  BASELINE_VERDICT_LABELS,
  RUN_RESULTS,
  RUN_RESULT_LABELS,
} from "../../lib/status";
import { Button } from "../ui/Button";
import { SelectField, type SelectOption } from "../ui/SelectField";

/** Search parameters that carry the runs filters, so a filtered list can be linked. */
export const FILTER_PARAMS = {
  result: "result",
  baselineVerdict: "baseline",
  verifier: "verifier",
  mutation: "mutation",
  runSetId: "run_set",
  mutationId: "mutation_id",
} as const satisfies Record<keyof RunFilters, string>;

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

function positiveInteger(value: string | null): number | undefined {
  if (value === null || !/^[1-9]\d{0,15}$/.test(value)) return undefined;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) ? parsed : undefined;
}

/**
 * The run a link opens (`?run=<id>`), for example from a coverage matrix cell
 * (PRD F8: a cell opens its run). It is not a filter: the list keeps its filters.
 */
export const RUN_PARAM = "run";

export function parseOpenRun(params: URLSearchParams): number | undefined {
  return positiveInteger(params.get(RUN_PARAM));
}

/** Reads the filters from the URL; unknown values are ignored. */
export function parseRunFilters(params: URLSearchParams): RunFilters {
  const result = params.get(FILTER_PARAMS.result);
  const verdict = params.get(FILTER_PARAMS.baselineVerdict);
  const mutation = params.get(FILTER_PARAMS.mutation);
  const verifier = params.get(FILTER_PARAMS.verifier);
  return {
    result: RUN_RESULTS.find((item) => item === result),
    baselineVerdict: BASELINE_VERDICTS.find((item) => item === verdict),
    verifier: verifier !== null && /^[\w.-]{1,64}$/.test(verifier) ? verifier : undefined,
    mutation: MUTATION_IDS.find((item) => item === mutation),
    runSetId: positiveInteger(params.get(FILTER_PARAMS.runSetId)),
    mutationId: positiveInteger(params.get(FILTER_PARAMS.mutationId)),
  };
}

/** Writes the filters into a copy of `params`, keeping every other parameter (the hash). */
export function writeRunFilters(params: URLSearchParams, filters: RunFilters): URLSearchParams {
  const next = new URLSearchParams(params);
  const values: Record<keyof RunFilters, string | undefined> = {
    result: filters.result,
    baselineVerdict: filters.baselineVerdict,
    verifier: filters.verifier,
    mutation: filters.mutation,
    runSetId: filters.runSetId === undefined ? undefined : String(filters.runSetId),
    mutationId: filters.mutationId === undefined ? undefined : String(filters.mutationId),
  };
  for (const key of Object.keys(FILTER_PARAMS) as (keyof RunFilters)[]) {
    const value = values[key];
    if (value === undefined) next.delete(FILTER_PARAMS[key]);
    else next.set(FILTER_PARAMS[key], value);
  }
  return next;
}

export function hasFilters(filters: RunFilters): boolean {
  return Object.values(filters).some((value) => value !== undefined);
}

export interface RunFilterBarProps {
  filters: RunFilters;
  onChange: (filters: RunFilters) => void;
  verifiers: readonly Pick<VerifierOut, "key" | "display_name" | "version">[];
  /** The run sets to filter by; without them (a shared run set) there is no run set filter. */
  runSets?: readonly Pick<RunSetOut, "id" | "name">[];
  mutationTitles: Readonly<Partial<Record<MutationId, string>>>;
}

/**
 * Filters of a run list: result, baseline verdict, verifier, mutation and run
 * set. A run has either a result or, for the baseline M12, a verdict, so
 * choosing one clears the other instead of asking for an empty list.
 */
export function RunFilterBar({
  filters,
  onChange,
  verifiers,
  runSets,
  mutationTitles,
}: RunFilterBarProps) {
  const resultOptions: SelectOption[] = [
    { value: "", label: "All results" },
    ...RUN_RESULTS.map((result) => ({ value: result, label: RUN_RESULT_LABELS[result] })),
  ];
  const verdictOptions: SelectOption[] = [
    { value: "", label: "All baseline verdicts" },
    ...BASELINE_VERDICTS.map((verdict) => ({
      value: verdict,
      label: BASELINE_VERDICT_LABELS[verdict],
    })),
  ];
  const verifierOptions: SelectOption[] = [
    { value: "", label: "All verifiers" },
    ...verifiers.map((verifier) => ({
      value: verifier.key,
      label: `${verifier.display_name} ${verifier.version}`,
    })),
  ];
  // A verifier or run set from a link that is not (yet) listed stays selectable.
  if (filters.verifier !== undefined && !verifiers.some((item) => item.key === filters.verifier)) {
    verifierOptions.push({ value: filters.verifier, label: filters.verifier });
  }
  const mutationOptions: SelectOption[] = [
    { value: "", label: "All mutations" },
    ...MUTATION_IDS.map((id) => ({
      value: id,
      label: mutationTitles[id] === undefined ? id : `${id} ${mutationTitles[id]}`,
    })),
  ];
  const runSetOptions: SelectOption[] | null =
    runSets === undefined
      ? null
      : [
          { value: "", label: "All run sets and single mutations" },
          ...runSets.map((runSet) => ({ value: String(runSet.id), label: runSet.name })),
        ];
  if (
    runSetOptions !== null &&
    filters.runSetId !== undefined &&
    !(runSets ?? []).some((item) => item.id === filters.runSetId)
  ) {
    runSetOptions.push({
      value: String(filters.runSetId),
      label: `Run set ${String(filters.runSetId)}`,
    });
  }

  return (
    <div role="group" aria-label="Filters" className="flex min-w-0 flex-col gap-sm">
      <div
        className={cn(
          "grid grid-cols-1 gap-md sm:grid-cols-2",
          runSetOptions === null ? "xl:grid-cols-4" : "lg:grid-cols-3 xl:grid-cols-5",
        )}
      >
        <SelectField
          label="Result"
          options={resultOptions}
          value={filters.result ?? ""}
          onChange={(event) => {
            const value = event.currentTarget.value;
            const result = RUN_RESULTS.find((item) => item === value);
            onChange({
              ...filters,
              result,
              baselineVerdict: result === undefined ? filters.baselineVerdict : undefined,
            });
          }}
        />
        <SelectField
          label="Baseline verdict"
          options={verdictOptions}
          value={filters.baselineVerdict ?? ""}
          onChange={(event) => {
            const value = event.currentTarget.value;
            const baselineVerdict = BASELINE_VERDICTS.find((item) => item === value);
            onChange({
              ...filters,
              baselineVerdict,
              result: baselineVerdict === undefined ? filters.result : undefined,
            });
          }}
        />
        <SelectField
          label="Verifier"
          options={verifierOptions}
          value={filters.verifier ?? ""}
          onChange={(event) => {
            const value = event.currentTarget.value;
            onChange({ ...filters, verifier: value === "" ? undefined : value });
          }}
        />
        <SelectField
          label="Mutation"
          options={mutationOptions}
          value={filters.mutation ?? ""}
          onChange={(event) => {
            const value = event.currentTarget.value;
            onChange({ ...filters, mutation: MUTATION_IDS.find((item) => item === value) });
          }}
        />
        {runSetOptions === null ? null : (
          <SelectField
            label="Run set"
            options={runSetOptions}
            value={filters.runSetId === undefined ? "" : String(filters.runSetId)}
            onChange={(event) => {
              onChange({ ...filters, runSetId: positiveInteger(event.currentTarget.value) });
            }}
          />
        )}
      </div>
      {!hasFilters(filters) ? null : (
        <div className="flex flex-wrap items-center gap-md">
          {filters.mutationId === undefined ? null : (
            <p className="type-body-sm text-primary">
              Showing the runs of mutation{" "}
              <code className="type-code-sm">{String(filters.mutationId)}</code> only.
            </p>
          )}
          <Button
            variant="secondary"
            onClick={() => {
              onChange({});
            }}
          >
            Clear filters
          </Button>
        </div>
      )}
    </div>
  );
}

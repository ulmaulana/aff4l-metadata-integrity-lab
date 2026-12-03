import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys, useCatalog, useVerifiers } from "../api/queries";
import type { MutationId, MutationOut, SignatureForm } from "../api/types";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { Page, PageSection } from "../components/page/Page";
import { ProfileControls } from "../components/page/ProfileControls";
import { QueryError, errorDetail, isUnauthorized } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { InputField } from "../components/ui/InputField";
import { SelectField } from "../components/ui/SelectField";
import { EmptyState, LoadingState } from "../components/ui/states";
import { formatDigest } from "../lib/format";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { formatTimestamp } from "../lib/time";

const columnHelper = dataTableColumnHelper<MutationOut>();

const mutationColumns = columnHelper.columns([
  columnHelper.accessor("catalog_id", { header: "Id", meta: { mono: true } }),
  columnHelper.accessor("title", { header: "Mutation" }),
  columnHelper.display({
    id: "profile",
    header: "Profile",
    cell: (info) =>
      `${HASH_ALGORITHM_LABELS[info.row.original.profile.hash_algorithm]} · ${info.row.original.profile.signature_form}`,
  }),
  columnHelper.accessor("changed_members", {
    header: "Changed members",
    meta: { mono: true },
    cell: (info) => (info.getValue().length === 0 ? "None (baseline)" : info.getValue().join(", ")),
  }),
  columnHelper.accessor("recipe_digest", {
    header: "Recipe",
    meta: { mono: true },
    cell: (info) => formatDigest(info.getValue().slice(0, 12)),
  }),
  columnHelper.accessor("created_at", {
    header: "Created",
    meta: { mono: true },
    cell: (info) => formatTimestamp(info.getValue()),
  }),
  columnHelper.display({
    id: "links",
    header: "Inspect",
    meta: { align: "end" },
    cell: (info) => (
      <div className="inline-flex flex-wrap justify-end gap-sm">
        <Link
          to={`/diff?mutation=${String(info.row.original.id)}`}
          className="underline underline-offset-2"
        >
          Open diff
        </Link>
        <Link
          to={`/containers/${String(info.row.original.mutated_container_id)}`}
          className="underline underline-offset-2"
        >
          Inspect
        </Link>
      </div>
    ),
  }),
]);

export function MutationsPage() {
  const { algorithm } = useHashAlgorithm();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const initialSource = searchParams.get("source") ?? "";

  const [sourceId, setSourceId] = useState(initialSource);
  const [mutationId, setMutationId] = useState<MutationId>("M1");
  const [signatureForm, setSignatureForm] = useState<SignatureForm>("cms");
  const [fieldIndex, setFieldIndex] = useState<string>("");
  const [newValue, setNewValue] = useState("");
  const [selectedVerifiers, setSelectedVerifiers] = useState<string[]>(["reference"]);
  const [runSetId, setRunSetId] = useState<string>("");

  const containers = useQuery({
    queryKey: queryKeys.containers("all"),
    queryFn: ({ signal }) => api.listContainers({ limit: 100 }, signal),
    retry: false,
  });

  const mutations = useQuery({
    queryKey: queryKeys.mutations(),
    queryFn: ({ signal }) => api.listMutations({ limit: 100 }, signal),
    retry: false,
  });

  const runSets = useQuery({
    queryKey: queryKeys.runSets,
    queryFn: ({ signal }) => api.listRunSets({ limit: 50 }, signal),
    retry: false,
  });

  const catalog = useCatalog(algorithm, signatureForm);
  const verifiers = useVerifiers();

  const effectiveSourceId =
    sourceId !== ""
      ? Number(sourceId)
      : containers.data?.items[0] !== undefined
        ? containers.data.items[0].id
        : null;

  const selectedContainer = containers.data?.items.find((c) => c.id === effectiveSourceId) ?? null;
  const effectiveSignatureForm: SignatureForm = selectedContainer?.signature_form ?? signatureForm;

  const applicability = useQuery({
    queryKey: queryKeys.containerApplicability(
      effectiveSourceId ?? 0,
      algorithm,
      effectiveSignatureForm,
    ),
    queryFn: ({ signal }) =>
      api.listApplicability(effectiveSourceId ?? 0, algorithm, effectiveSignatureForm, signal),
    enabled: effectiveSourceId !== null,
    retry: false,
  });

  const targetMember =
    mutationId === "M3" || mutationId === "M4" ? "information.turtle.2" : "information.turtle";
  const editsValue =
    mutationId === "M1" || mutationId === "M2" || mutationId === "M3" || mutationId === "M4";

  const fields = useQuery({
    queryKey: queryKeys.containerFields(effectiveSourceId ?? 0, targetMember),
    queryFn: ({ signal }) => api.listEditableFields(effectiveSourceId ?? 0, targetMember, signal),
    enabled: effectiveSourceId !== null && editsValue,
    retry: false,
  });

  const create = useMutation({
    mutationFn: api.createMutation,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["mutations"] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.invalidateQueries({ queryKey: ["containers"] });
    },
  });

  const applicabilityMap = new Map(
    (applicability.data?.items ?? []).map((item) => [item.mutation, item]),
  );

  const toggleVerifier = (key: string) => {
    setSelectedVerifiers((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    );
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (effectiveSourceId === null) return;
    create.mutate({
      source_container_id: effectiveSourceId,
      mutation: mutationId,
      hash_algorithm: algorithm,
      signature_form: effectiveSignatureForm,
      field_index: editsValue && fieldIndex !== "" ? Number(fieldIndex) : null,
      new_value: editsValue && newValue !== "" ? newValue : null,
      verifiers: selectedVerifiers,
      run_set_id: runSetId === "" ? null : Number(runSetId),
    });
  };

  const signedOut =
    (containers.isError && isUnauthorized(containers.error)) ||
    (mutations.isError && isUnauthorized(mutations.error));
  const hasContainers = (containers.data?.items.length ?? 0) > 0;

  return (
    <Page
      title="Mutations"
      description="One controlled change to one element of a container. Each mutation is stored as a recipe so it can be replayed."
      actions={<ProfileControls />}
    >
      {signedOut ? (
        <EmptyState
          title="No mutations yet."
          description="Open a container and choose a mutation to apply. Its mutated container appears here."
          action={
            <Button asChild variant="secondary">
              <Link to="/containers">Open containers</Link>
            </Button>
          }
        />
      ) : (
        <>
          {hasContainers ? (
            <PageSection title="Apply a mutation">
              <form noValidate onSubmit={onSubmit} className="flex flex-col items-start gap-md">
                <div className="grid w-full max-w-192 grid-cols-1 gap-md md:grid-cols-2">
                  <SelectField
                    label="Source container"
                    value={effectiveSourceId === null ? "" : String(effectiveSourceId)}
                    disabled={create.isPending}
                    onChange={(event) => {
                      setSourceId(event.currentTarget.value);
                      setFieldIndex("");
                    }}
                  >
                    {(containers.data?.items ?? []).map((container) => (
                      <option key={container.id} value={String(container.id)}>
                        #{container.id} · {container.display_name} (
                        {container.signature_form ?? "unsigned"})
                      </option>
                    ))}
                  </SelectField>

                  <SelectField
                    label="Mutation"
                    value={mutationId}
                    disabled={create.isPending}
                    onChange={(event) => {
                      setMutationId(event.currentTarget.value as MutationId);
                      setFieldIndex("");
                    }}
                  >
                    {(catalog.data?.entries ?? []).map((entry) => {
                      const info = applicabilityMap.get(entry.id);
                      const suffix =
                        info !== undefined && !info.applicable
                          ? ` — not applicable (${info.reason ?? ""})`
                          : "";
                      return (
                        <option key={entry.id} value={entry.id}>
                          {entry.id}: {entry.title}
                          {suffix}
                        </option>
                      );
                    })}
                  </SelectField>

                  {selectedContainer?.signature_form === null ? (
                    <SelectField
                      label="Signature profile"
                      value={signatureForm}
                      disabled={create.isPending}
                      onChange={(event) => {
                        const value = event.currentTarget.value;
                        if (value === "cms" || value === "raw") setSignatureForm(value);
                      }}
                    >
                      <option value="cms">Detached CMS</option>
                      <option value="raw">Raw signature</option>
                    </SelectField>
                  ) : null}

                  <SelectField
                    label="Run set (optional)"
                    value={runSetId}
                    disabled={create.isPending}
                    onChange={(event) => {
                      setRunSetId(event.currentTarget.value);
                    }}
                  >
                    <option value="">Standalone mutation</option>
                    {(runSets.data?.items ?? []).map((item) => (
                      <option key={item.id} value={String(item.id)}>
                        #{item.id} · {item.name}
                      </option>
                    ))}
                  </SelectField>

                  {editsValue && (fields.data?.fields.length ?? 0) > 0 ? (
                    <>
                      <SelectField
                        label={`Target field in ${targetMember}`}
                        value={fieldIndex}
                        disabled={create.isPending}
                        onChange={(event) => {
                          setFieldIndex(event.currentTarget.value);
                        }}
                      >
                        <option value="">Default target field</option>
                        {(fields.data?.fields ?? []).map((field) => (
                          <option key={field.index} value={String(field.index)}>
                            Line {field.line}: {field.predicate} = {field.value.slice(0, 48)}
                          </option>
                        ))}
                      </SelectField>
                      <InputField
                        label="New value (optional)"
                        placeholder="Leave empty for the protocol default"
                        value={newValue}
                        disabled={create.isPending}
                        onChange={(event) => {
                          setNewValue(event.currentTarget.value);
                        }}
                      />
                    </>
                  ) : null}
                </div>

                <fieldset className="flex flex-col gap-xs">
                  <legend className="type-label-md text-secondary">Verifiers to run</legend>
                  <div className="flex flex-wrap gap-lg">
                    {(verifiers.data?.verifiers ?? []).map((verifier) => (
                      <label
                        key={verifier.key}
                        className="inline-flex items-center gap-sm type-body-sm text-primary"
                      >
                        <input
                          type="checkbox"
                          checked={selectedVerifiers.includes(verifier.key)}
                          disabled={create.isPending}
                          onChange={() => {
                            toggleVerifier(verifier.key);
                          }}
                        />
                        {verifier.display_name} {verifier.version} ({verifier.mode})
                      </label>
                    ))}
                  </div>
                </fieldset>

                <Button type="submit" variant="primary" disabled={create.isPending}>
                  {create.isPending ? "Running mutation" : "Run mutation"}
                </Button>
              </form>

              {create.isSuccess ? (
                <p role="status" className="type-body-md text-primary">
                  Applied {create.data.mutation.catalog_id} and started{" "}
                  {String(create.data.runs.length)} {create.data.runs.length === 1 ? "run" : "runs"}
                  .{" "}
                  <Link
                    to={`/diff?mutation=${String(create.data.mutation.id)}`}
                    className="underline underline-offset-2"
                  >
                    Open diff
                  </Link>{" "}
                  ·{" "}
                  <Link to="/runs" className="underline underline-offset-2">
                    Open runs
                  </Link>
                </p>
              ) : null}

              {create.isError ? (
                <p role="alert" className="type-body-sm text-primary">
                  {errorDetail(create.error)}
                </p>
              ) : null}
            </PageSection>
          ) : null}

          <PageSection
            title="Your mutations"
            aside={
              mutations.data === undefined ? undefined : `${String(mutations.data.total)} total`
            }
          >
            {mutations.isPending ? (
              <LoadingState label="Loading your mutations." />
            ) : mutations.isError ? (
              <QueryError
                step="Loading mutations"
                error={mutations.error}
                onRetry={() => {
                  void mutations.refetch();
                }}
              />
            ) : mutations.data.items.length === 0 ? (
              <EmptyState
                title="No mutations yet."
                description="Open a container and choose a mutation to apply. Its mutated container appears here."
                action={
                  <Button asChild variant="secondary">
                    <Link to="/containers">Open containers</Link>
                  </Button>
                }
              />
            ) : (
              <DataTable
                caption={`Your mutations (${String(mutations.data.total)})`}
                captionHidden
                columns={mutationColumns}
                data={mutations.data.items}
                getRowId={(row) => String(row.id)}
              />
            )}
          </PageSection>
        </>
      )}
    </Page>
  );
}

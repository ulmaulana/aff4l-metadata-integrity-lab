import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type SubmitEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys, useCatalog, useVerifiers } from "../api/queries";
import type { MutationId, RunSetOut, ShareLinkOut, SignatureForm } from "../api/types";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { CoverageMatrix } from "../components/coverage/CoverageMatrix";
import { Page, PageSection } from "../components/page/Page";
import { ProfileControls, SIGNATURE_FORM_LABELS } from "../components/page/ProfileControls";
import { QueryError, errorDetail, isUnauthorized } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { DisplayNumeral, DisplayRow } from "../components/ui/DisplayRow";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { InputField } from "../components/ui/InputField";
import { SelectField } from "../components/ui/SelectField";
import { TonalNumeralStack } from "../components/ui/TonalNumeralStack";
import { EmptyState, LoadingState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { formatTimestamp } from "../lib/time";

export type { SignatureForm };

/** URL search parameter that carries the signature form on the coverage page. */
export const SIGNATURE_PARAM = "signature";

function parseSignatureForm(value: string | null): SignatureForm {
  return value === "raw" ? "raw" : "cms";
}

const runSetHelper = dataTableColumnHelper<RunSetOut>();
const shareLinkHelper = dataTableColumnHelper<ShareLinkOut>();

/** /coverage without a run set: lists run sets and lets a researcher create one. */
export function CoverageIndexPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [cmsSourceId, setCmsSourceId] = useState("");
  const [rawSourceId, setRawSourceId] = useState("");
  const [selectedVerifiers, setSelectedVerifiers] = useState<string[]>(["reference"]);
  const [formError, setFormError] = useState<string | null>(null);

  const runSets = useQuery({
    queryKey: queryKeys.runSets,
    queryFn: ({ signal }) => api.listRunSets({ limit: 50 }, signal),
    retry: false,
  });

  const containers = useQuery({
    queryKey: queryKeys.containers("all"),
    queryFn: ({ signal }) => api.listContainers({ limit: 100 }, signal),
    retry: false,
  });

  const verifiers = useVerifiers();

  const create = useMutation({
    mutationFn: api.createRunSet,
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.runSets });
      void navigate(`/coverage/${String(created.id)}`);
    },
  });

  const remove = useMutation({
    mutationFn: api.deleteRunSet,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.runSets });
    },
  });

  const cmsContainers = (containers.data?.items ?? []).filter((c) => c.signature_form === "cms");
  const rawContainers = (containers.data?.items ?? []).filter((c) => c.signature_form === "raw");

  const toggleVerifier = (key: string) => {
    setSelectedVerifiers((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    );
  };

  const onCreate = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const sources: { signature_form: SignatureForm; container_id: number }[] = [];
    if (cmsSourceId !== "") {
      sources.push({ signature_form: "cms", container_id: Number(cmsSourceId) });
    }
    if (rawSourceId !== "") {
      sources.push({ signature_form: "raw", container_id: Number(rawSourceId) });
    }
    if (name.trim() === "") {
      setFormError("Enter a name for the run set.");
      return;
    }
    if (sources.length === 0) {
      setFormError("Choose at least one signed source container (CMS or Raw).");
      return;
    }
    if (selectedVerifiers.length === 0) {
      setFormError("Choose at least one verifier.");
      return;
    }
    setFormError(null);
    create.mutate({ name: name.trim(), sources, verifiers: selectedVerifiers });
  };

  const columns = runSetHelper.columns([
    runSetHelper.accessor("name", {
      header: "Run set",
      cell: (info) => (
        <Link
          to={`/coverage/${String(info.row.original.id)}`}
          className="underline underline-offset-2"
        >
          {info.getValue()}
        </Link>
      ),
    }),
    runSetHelper.accessor("run_count", {
      header: "Runs",
      meta: { align: "end" },
    }),
    runSetHelper.display({
      id: "statuses",
      header: "Status",
      cell: (info) =>
        Object.entries(info.row.original.status_counts)
          .map(([status, count]) => `${status.replaceAll("_", " ")}: ${String(count)}`)
          .join(" · "),
    }),
    runSetHelper.accessor("created_at", {
      header: "Created",
      meta: { mono: true },
      cell: (info) => formatTimestamp(info.getValue()),
    }),
    runSetHelper.display({
      id: "actions",
      header: "Actions",
      meta: { align: "end" },
      cell: (info) => (
        <Button
          variant="secondary"
          disabled={remove.isPending}
          onClick={() => {
            remove.mutate(info.row.original.id);
          }}
        >
          Delete
        </Button>
      ),
    }),
  ]);

  const signedOut = runSets.isError && isUnauthorized(runSets.error);

  return (
    <Page
      title="Coverage"
      description="Mutations as rows, verifiers as columns, one result per cell."
    >
      {signedOut ? (
        <EmptyState
          title="No run set selected."
          description="Open a run set from Runs to see its coverage matrix."
          action={
            <Button asChild variant="secondary">
              <Link to="/runs">Open runs</Link>
            </Button>
          }
        />
      ) : (
        <>
          {cmsContainers.length > 0 || rawContainers.length > 0 ? (
            <PageSection title="Create run set">
              <form noValidate onSubmit={onCreate} className="flex flex-col items-start gap-md">
                <div className="grid w-full max-w-216 grid-cols-1 gap-md md:grid-cols-3">
                  <InputField
                    label="Run set name"
                    placeholder="Evaluation matrix"
                    value={name}
                    disabled={create.isPending}
                    onChange={(event) => {
                      setName(event.currentTarget.value);
                    }}
                  />
                  <SelectField
                    label="Detached CMS source"
                    value={cmsSourceId}
                    disabled={create.isPending}
                    onChange={(event) => {
                      setCmsSourceId(event.currentTarget.value);
                    }}
                  >
                    <option value="">None</option>
                    {cmsContainers.map((container) => (
                      <option key={container.id} value={String(container.id)}>
                        #{container.id} · {container.display_name}
                      </option>
                    ))}
                  </SelectField>
                  <SelectField
                    label="Raw signature source"
                    value={rawSourceId}
                    disabled={create.isPending}
                    onChange={(event) => {
                      setRawSourceId(event.currentTarget.value);
                    }}
                  >
                    <option value="">None</option>
                    {rawContainers.map((container) => (
                      <option key={container.id} value={String(container.id)}>
                        #{container.id} · {container.display_name}
                      </option>
                    ))}
                  </SelectField>
                </div>

                <fieldset className="flex flex-col gap-xs">
                  <legend className="type-label-md text-secondary">Verifiers</legend>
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
                        {verifier.display_name} {verifier.version}
                      </label>
                    ))}
                  </div>
                </fieldset>

                {formError === null ? null : (
                  <p role="alert" className="type-body-sm text-primary">
                    {formError}
                  </p>
                )}
                {create.isError ? (
                  <p role="alert" className="type-body-sm text-primary">
                    {errorDetail(create.error)}
                  </p>
                ) : null}

                <Button type="submit" variant="primary" disabled={create.isPending}>
                  {create.isPending ? "Creating run set" : "Create run set"}
                </Button>
              </form>
            </PageSection>
          ) : null}

          <PageSection
            title="Your run sets"
            aside={runSets.data === undefined ? undefined : `${String(runSets.data.total)} total`}
          >
            {runSets.isPending ? (
              <LoadingState label="Loading run sets." />
            ) : runSets.isError ? (
              <QueryError
                step="Loading run sets"
                error={runSets.error}
                onRetry={() => {
                  void runSets.refetch();
                }}
              />
            ) : runSets.data.items.length === 0 ? (
              <EmptyState
                title="No run set selected."
                description="Open a run set from Runs to see its coverage matrix."
                action={
                  <Button asChild variant="secondary">
                    <Link to="/runs">Open runs</Link>
                  </Button>
                }
              />
            ) : (
              <DataTable
                caption={`Your run sets (${String(runSets.data.total)})`}
                captionHidden
                columns={columns}
                data={runSets.data.items}
                getRowId={(row) => String(row.id)}
              />
            )}
          </PageSection>
        </>
      )}
    </Page>
  );
}

/** Coverage matrix of one run set (PRD F8). */
export function CoverageMatrixPage() {
  const { runSetId = "" } = useParams();
  const numericId = /^\d+$/.test(runSetId) ? Number(runSetId) : null;
  const { algorithm } = useHashAlgorithm();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const signatureForm = parseSignatureForm(searchParams.get(SIGNATURE_PARAM));
  const signatureLabel = SIGNATURE_FORM_LABELS[signatureForm];
  const [allowRerun, setAllowRerun] = useState(false);
  const [newShareUrl, setNewShareUrl] = useState<string | null>(null);
  const [importStatus, setImportStatus] = useState<string | null>(null);
  const autoProcessed = useRef<number | null>(null);

  const runSet = useQuery({
    queryKey: queryKeys.runSet(numericId ?? 0),
    queryFn: ({ signal }) => api.getRunSet(numericId ?? 0, signal),
    enabled: numericId !== null,
    retry: false,
  });

  const matrix = useQuery({
    queryKey: queryKeys.runSetMatrix(numericId ?? 0, algorithm, signatureForm),
    queryFn: ({ signal }) => api.getRunSetMatrix(numericId ?? 0, algorithm, signatureForm, signal),
    enabled: numericId !== null && runSet.data !== undefined,
    retry: false,
  });

  const shareLinks = useQuery({
    queryKey: queryKeys.shareLinks(numericId ?? 0),
    queryFn: ({ signal }) => api.listShareLinks(numericId ?? 0, signal),
    enabled: numericId !== null && runSet.data !== undefined,
    retry: false,
  });

  const importPlan = useQuery({
    queryKey: queryKeys.runSetImportPlan(numericId ?? 0),
    queryFn: ({ signal }) => api.getRunSetImportPlan(numericId ?? 0, signal),
    enabled: numericId !== null && runSet.data !== undefined,
    retry: false,
  });

  const catalog = useCatalog(algorithm, signatureForm);

  const processBatch = useMutation({
    mutationFn: () => api.processRunSet(numericId ?? 0),
    onSuccess: () => {
      if (numericId === null) return;
      void queryClient.invalidateQueries({ queryKey: queryKeys.runSet(numericId) });
      void queryClient.invalidateQueries({ queryKey: ["run-set", numericId, "matrix"] });
    },
  });

  const queuedCount =
    (runSet.data?.status_counts.queued ?? 0) + (runSet.data?.status_counts.pending ?? 0);

  // Trigger one batch while the run set page is open if runs are waiting (PRD F7, ADR 0006).
  useEffect(() => {
    if (
      numericId !== null &&
      queuedCount > 0 &&
      autoProcessed.current !== numericId &&
      !processBatch.isPending
    ) {
      autoProcessed.current = numericId;
      processBatch.mutate();
    }
  }, [numericId, queuedCount, processBatch]);

  const createLink = useMutation({
    mutationFn: () => api.createShareLink(numericId ?? 0, allowRerun),
    onSuccess: (created) => {
      setNewShareUrl(`${window.location.origin}/share#${created.token}`);
      if (numericId !== null) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.shareLinks(numericId) });
      }
    },
  });

  const revokeLink = useMutation({
    mutationFn: (linkId: number) => api.revokeShareLink(numericId ?? 0, linkId),
    onSuccess: () => {
      if (numericId !== null) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.shareLinks(numericId) });
      }
    },
  });

  const importManifests = useMutation({
    mutationFn: async (file: File) => {
      const parsed: unknown = JSON.parse(await file.text());
      const manifests = Array.isArray(parsed)
        ? (parsed as Record<string, unknown>[])
        : typeof parsed === "object" &&
            parsed !== null &&
            "runs" in parsed &&
            Array.isArray(parsed.runs)
          ? (parsed.runs as Record<string, unknown>[]).map((entry) => {
              const inner = entry.manifest;
              return typeof inner === "object" && inner !== null
                ? (inner as Record<string, unknown>)
                : entry;
            })
          : null;
      if (manifests === null || manifests.length === 0) {
        throw new Error("The JSON file must contain an array of run manifests.");
      }
      return api.importRunSetManifests(numericId ?? 0, manifests);
    },
    onSuccess: (result) => {
      setImportStatus(`Imported ${String(result.imported.length)} runs.`);
      if (numericId !== null) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.runSet(numericId) });
        void queryClient.invalidateQueries({ queryKey: ["run-set", numericId, "matrix"] });
        void queryClient.invalidateQueries({ queryKey: queryKeys.runSetImportPlan(numericId) });
      }
    },
    onError: (error) => {
      setImportStatus(errorDetail(error));
    },
  });

  const titles: Partial<Record<MutationId, string>> = {};
  for (const entry of catalog.data?.entries ?? []) {
    titles[entry.id] = entry.title;
  }

  const missedTotal =
    matrix.data === undefined
      ? 0
      : matrix.data.column_summaries
          .filter((summary) => summary.counts)
          .reduce((sum, summary) => sum + summary.missed, 0);

  const shareColumns = shareLinkHelper.columns([
    shareLinkHelper.accessor("id", { header: "Link", meta: { mono: true } }),
    shareLinkHelper.accessor("allow_rerun", {
      header: "Examiner re-run",
      cell: (info) => (info.getValue() ? "Allowed" : "Read-only"),
    }),
    shareLinkHelper.accessor("active", {
      header: "Status",
      cell: (info) => (info.getValue() ? "Active" : "Revoked"),
    }),
    shareLinkHelper.accessor("created_at", {
      header: "Created",
      meta: { mono: true },
      cell: (info) => formatTimestamp(info.getValue()),
    }),
    shareLinkHelper.display({
      id: "revoke",
      header: "Actions",
      meta: { align: "end" },
      cell: (info) =>
        info.row.original.active ? (
          <Button
            variant="secondary"
            disabled={revokeLink.isPending}
            onClick={() => {
              revokeLink.mutate(info.row.original.id);
            }}
          >
            Revoke link
          </Button>
        ) : (
          "—"
        ),
    }),
  ]);

  return (
    <Page
      eyebrow="Run set"
      title="Coverage matrix"
      description={
        <>
          Run set <code className="type-code-sm text-primary">{runSetId}</code>
          {runSet.data === undefined ? null : <> · {runSet.data.name}</>} ·{" "}
          {HASH_ALGORITHM_LABELS[algorithm]} · {signatureLabel}
        </>
      }
      actions={
        <ProfileControls
          signature={{
            value: signatureForm,
            onValueChange: (next) => {
              setSearchParams(
                (current) => {
                  const params = new URLSearchParams(current);
                  params.set(SIGNATURE_PARAM, next);
                  return params;
                },
                { replace: true },
              );
            },
          }}
        />
      }
    >
      {numericId === null ? (
        <EmptyState
          title="No results in this run set yet."
          description="Run a mutation to fill the matrix. Each cell opens its run."
          action={
            <Button asChild variant="primary">
              <Link to="/mutations">Run mutation</Link>
            </Button>
          }
        />
      ) : runSet.isPending ? (
        <LoadingState label="Loading run set." />
      ) : runSet.isError ? (
        <QueryError
          step="Loading run set"
          error={runSet.error}
          onRetry={() => {
            void runSet.refetch();
          }}
        />
      ) : matrix.isPending || matrix.data === undefined ? (
        <LoadingState label="Loading coverage matrix." />
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-xl">
            <div className="flex min-w-0 flex-1 flex-col gap-md">
              <DisplayRow
                label="Run set"
                name={runSet.data.name}
                value={<DisplayNumeral>{runSet.data.run_count}</DisplayNumeral>}
                unit="runs"
              />
              <EngravedDivider />
              <div className="flex flex-wrap gap-sm">
                {queuedCount > 0 ? (
                  <Button
                    variant="primary"
                    disabled={processBatch.isPending}
                    onClick={() => {
                      processBatch.mutate();
                    }}
                  >
                    {processBatch.isPending
                      ? "Processing runs"
                      : `Process queued (${String(queuedCount)})`}
                  </Button>
                ) : null}
                <Button asChild variant="secondary">
                  <a href={`/api/run-sets/${String(numericId)}/export.csv`} download>
                    Export CSV
                  </a>
                </Button>
                <Button asChild variant="secondary">
                  <a href={`/api/run-sets/${String(numericId)}/export.json`} download>
                    Export JSON
                  </a>
                </Button>
                <Button asChild variant="secondary">
                  <Link to={`/runs?run_set_id=${String(numericId)}`}>Open runs</Link>
                </Button>
              </div>
            </div>
            <TonalNumeralStack
              label="Coverage summary"
              context={{ value: matrix.data.supported_total, unit: "supported" }}
              middle={{ value: matrix.data.detected_total, unit: "detected" }}
              verdict={{ value: missedTotal, unit: "missed" }}
            />
          </div>

          <EngravedDivider />

          <CoverageMatrix
            caption={`Coverage matrix, ${HASH_ALGORITHM_LABELS[algorithm]}, ${signatureLabel}`}
            matrix={matrix.data}
            verifiers={runSet.data.plan.verifiers}
            mutationTitles={titles}
            runHref={(runId) => `/runs?run_set_id=${String(numericId)}&run=${String(runId)}`}
          />

          <PageSection title="Share links">
            <div className="flex flex-wrap items-center gap-md">
              <label className="inline-flex items-center gap-sm type-body-sm text-primary">
                <input
                  type="checkbox"
                  checked={allowRerun}
                  onChange={(event) => {
                    setAllowRerun(event.currentTarget.checked);
                  }}
                />
                Allow signed-in examiners to re-run
              </label>
              <Button
                variant="secondary"
                disabled={createLink.isPending}
                onClick={() => {
                  createLink.mutate();
                }}
              >
                Create share link
              </Button>
            </div>
            {newShareUrl === null ? null : (
              <p
                role="status"
                className="border-l-2 border-l-primary bg-on-primary px-md py-sm type-code-sm break-all text-primary"
              >
                Share link (shown once): {newShareUrl}
              </p>
            )}
            {shareLinks.data !== undefined && shareLinks.data.links.length > 0 ? (
              <DataTable
                caption="Share links for this run set"
                captionHidden
                columns={shareColumns}
                data={shareLinks.data.links}
                getRowId={(row) => String(row.id)}
              />
            ) : null}
          </PageSection>

          <PageSection title="External verifier imports">
            <p className="max-w-[72ch] type-body-sm text-secondary">
              Runs for verifiers executed outside the service (such as aff4-forensic via the Linux
              CLI) are imported here. Each manifest is checked against this run set&apos;s recipe
              and container digests.
            </p>
            <div className="flex flex-wrap items-end gap-md">
              {importPlan.data !== undefined && importPlan.data.items.length > 0 ? (
                <Button
                  variant="secondary"
                  onClick={() => {
                    api.downloadJsonFile(
                      importPlan.data,
                      `run-set-${String(numericId)}-import-plan.json`,
                    );
                  }}
                >
                  Download import plan ({String(importPlan.data.items.length)})
                </Button>
              ) : (
                <p className="type-body-sm text-secondary">No runs are waiting for import.</p>
              )}
              <InputField
                label="Import manifests JSON"
                type="file"
                accept=".json,application/json"
                disabled={importManifests.isPending}
                onChange={(event) => {
                  const selected = event.currentTarget.files?.[0];
                  if (selected !== undefined) importManifests.mutate(selected);
                }}
              />
            </div>
            {importStatus === null ? null : (
              <p role="status" className="type-body-sm text-primary">
                {importStatus}
              </p>
            )}
          </PageSection>
        </>
      )}
    </Page>
  );
}

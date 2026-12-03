import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys, useVerifiers } from "../api/queries";
import type { MutationId, Result, RunOut, RunStatus } from "../api/types";
import { Page, PageSection } from "../components/page/Page";
import { QueryError, isUnauthorized } from "../components/page/SignInPrompt";
import { ManualResultForm } from "../components/runs/ManualResultForm";
import { Button } from "../components/ui/Button";
import { CodeViewer } from "../components/ui/CodeViewer";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { RunStrip, type RunStripRun } from "../components/ui/RunStrip";
import { SelectField } from "../components/ui/SelectField";
import { StatusMark } from "../components/ui/StatusMark";
import { EmptyState, LoadingState } from "../components/ui/states";
import { formatDigest } from "../lib/format";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { RUN_STATUS_LABELS, runProgress } from "../lib/status";
import { formatTimestamp } from "../lib/time";

const MUTATION_IDS: readonly MutationId[] = [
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

function ExpandedRunDetail({ run, onUpdated }: { run: RunOut; onUpdated: () => void }) {
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: queryKeys.run(run.id),
    queryFn: ({ signal }) => api.getRun(run.id, signal),
    retry: false,
  });

  const downloadAttachment = async () => {
    try {
      setDownloadError(null);
      const ticket = await api.getRunAttachmentDownloadUrl(run.id);
      api.openSignedDownload(ticket);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "Downloading attachment failed.");
    }
  };

  if (detail.isPending) return <LoadingState label="Loading run manifest." className="py-md" />;
  if (detail.isError) {
    return (
      <QueryError
        step="Loading run manifest"
        error={detail.error}
        onRetry={() => {
          void detail.refetch();
        }}
      />
    );
  }

  const data = detail.data;
  return (
    <div className="flex flex-col gap-md">
      <div className="flex flex-wrap items-center gap-md type-body-sm text-secondary">
        <span>Run #{data.id}</span>
        {data.run_set_id === null ? null : (
          <Link
            to={`/coverage/${String(data.run_set_id)}`}
            className="text-primary underline underline-offset-2"
          >
            Run set #{data.run_set_id}
          </Link>
        )}
        <Link
          to={`/diff?mutation=${String(data.mutation_id)}`}
          className="text-primary underline underline-offset-2"
        >
          Open diff
        </Link>
        {data.manual ? <span>Manually recorded</span> : null}
        {data.imported ? <span>Imported</span> : null}
        {!data.capability_confirmed ? <span>Capability unconfirmed</span> : null}
      </div>

      {data.manifest === null ? (
        <p className="type-body-sm text-secondary">
          Status: {data.status.replaceAll("_", " ")}. No manifest recorded yet.
        </p>
      ) : (
        <div className="flex flex-col gap-sm">
          <p className="type-body-sm text-secondary">
            Specification: {data.manifest.spec_revision} · Duration {data.manifest.duration_ms} ms ·
            Exit code {data.manifest.exit_code === null ? "—" : String(data.manifest.exit_code)} ·
            Sandboxed: {data.manifest.sandboxed ? "yes" : "no"}
            {data.manifest.openssl_version === null ? "" : ` · ${data.manifest.openssl_version}`}
          </p>
          <p className="type-code-sm break-words text-secondary">
            Container digest: {formatDigest(data.manifest.container_digest)}
          </p>
          {data.manifest.error === null ? null : (
            <p className="type-body-sm text-primary">Reported error: {data.manifest.error}</p>
          )}
          <CodeViewer title="Captured output" code={data.manifest.output} />
        </div>
      )}

      {data.attachment === null ? null : (
        <div className="flex flex-wrap items-center gap-md">
          <span className="type-body-sm text-secondary">
            Evidence attachment ({data.attachment.content_type})
          </span>
          <Button
            variant="secondary"
            onClick={() => {
              void downloadAttachment();
            }}
          >
            Download evidence
          </Button>
        </div>
      )}

      {downloadError === null ? null : (
        <p role="alert" className="type-body-sm text-primary">
          {downloadError}
        </p>
      )}

      {data.status === "awaiting_manual" ? (
        <ManualResultForm
          runId={data.id}
          verifierLabel={`${data.verifier.display_name} ${data.verifier.version}`}
          onRecorded={() => {
            void detail.refetch();
            onUpdated();
          }}
        />
      ) : null}
    </div>
  );
}

const columnHelper = dataTableColumnHelper<RunOut>();

export function RunsPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const resultFilter = (searchParams.get("result") ?? "") as "" | Result;
  const verifierFilter = searchParams.get("verifier") ?? "";
  const mutationFilter = (searchParams.get("mutation") ?? "") as "" | MutationId;
  const statusFilter = (searchParams.get("status") ?? "") as "" | RunStatus;
  const runSetFilter = searchParams.get("run_set_id") ?? "";
  const [actionError, setActionError] = useState<string | null>(null);

  const filters: api.RunListParams = {
    limit: 100,
    ...(resultFilter === "" ? {} : { result: resultFilter }),
    ...(verifierFilter === "" ? {} : { verifier: verifierFilter }),
    ...(mutationFilter === "" ? {} : { mutation: mutationFilter }),
    ...(statusFilter === "" ? {} : { status: statusFilter }),
    ...(/^\d+$/.test(runSetFilter) ? { run_set_id: Number(runSetFilter) } : {}),
  };

  const runs = useQuery({
    queryKey: queryKeys.runs({ ...filters }),
    queryFn: ({ signal }) => api.listRuns(filters, signal),
    retry: false,
  });

  const verifiers = useVerifiers();

  const rerun = useMutation({
    mutationFn: api.rerunRun,
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
    onError: (error) => {
      setActionError(error instanceof Error ? error.message : "Re-running failed.");
    },
  });

  const updateFilter = (key: string, value: string) => {
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value === "") next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };

  const columns = columnHelper.columns([
    columnHelper.accessor("catalog_id", { header: "Mutation", meta: { mono: true } }),
    columnHelper.display({
      id: "verifier",
      header: "Verifier",
      cell: (info) =>
        `${info.row.original.verifier.display_name} ${info.row.original.verifier.version}`,
    }),
    columnHelper.display({
      id: "profile",
      header: "Profile",
      cell: (info) =>
        `${HASH_ALGORITHM_LABELS[info.row.original.profile.hash_algorithm]} · ${info.row.original.profile.signature_form}`,
    }),
    columnHelper.display({
      id: "outcome",
      header: "Result",
      cell: (info) => {
        const row = info.row.original;
        if (row.baseline_verdict !== null) {
          return <StatusMark baseline={row.baseline_verdict} size="sm" />;
        }
        if (row.result !== null) {
          return <StatusMark result={row.result} size="sm" />;
        }
        const progress = runProgress(row.status);
        if (progress !== null) {
          return <StatusMark progress={progress} size="sm" />;
        }
        return (
          <span className="type-label-sm text-secondary">{RUN_STATUS_LABELS[row.status]}</span>
        );
      },
    }),
    columnHelper.display({
      id: "provenance",
      header: "Source",
      cell: (info) => {
        const row = info.row.original;
        const labels: string[] = [];
        if (row.manual) labels.push("Manual");
        if (row.imported) labels.push("Imported");
        if (!row.capability_confirmed) labels.push("Unconfirmed");
        return labels.length === 0 ? "In service" : labels.join(" · ");
      },
    }),
    columnHelper.accessor("finished_at", {
      header: "Finished",
      meta: { mono: true },
      cell: (info) => {
        const value = info.getValue();
        return value === null ? "—" : formatTimestamp(value);
      },
    }),
    columnHelper.display({
      id: "actions",
      header: "Actions",
      meta: { align: "end" },
      cell: (info) => (
        <Button
          variant="secondary"
          disabled={rerun.isPending}
          onClick={() => {
            rerun.mutate(info.row.original.id);
          }}
        >
          Re-run
        </Button>
      ),
    }),
  ]);

  const stripRuns: RunStripRun[] = [];
  for (const item of runs.data?.items ?? []) {
    if (item.finished_at === null) continue;
    const base = {
      id: String(item.id),
      finishedAt: item.finished_at,
      description: `${item.catalog_id} on ${item.verifier.display_name}`,
    };
    if (item.result !== null) {
      stripRuns.push({ ...base, result: item.result });
    } else if (item.baseline_verdict !== null) {
      stripRuns.push({ ...base, baseline: item.baseline_verdict });
    }
  }

  const signedOut = runs.isError && isUnauthorized(runs.error);
  const hasFilters =
    resultFilter !== "" ||
    verifierFilter !== "" ||
    mutationFilter !== "" ||
    statusFilter !== "" ||
    runSetFilter !== "";

  return (
    <Page
      title="Runs"
      description="One verifier executed once on one mutated container. Filter by result, verifier and mutation."
    >
      {signedOut ? (
        <EmptyState
          title="No runs yet."
          description="Run a mutation to see results here."
          action={
            <Button asChild variant="primary">
              <Link to="/mutations">Run mutation</Link>
            </Button>
          }
        />
      ) : runs.isPending ? (
        <LoadingState label="Loading runs." />
      ) : runs.isError ? (
        <QueryError
          step="Loading runs"
          error={runs.error}
          onRetry={() => {
            void runs.refetch();
          }}
        />
      ) : runs.data.items.length === 0 && !hasFilters ? (
        <EmptyState
          title="No runs yet."
          description="Run a mutation to see results here."
          action={
            <Button asChild variant="primary">
              <Link to="/mutations">Run mutation</Link>
            </Button>
          }
        />
      ) : (
        <>
          <div className="grid max-w-240 grid-cols-1 gap-md sm:grid-cols-2 lg:grid-cols-4">
            <SelectField
              label="Result"
              value={resultFilter}
              onChange={(event) => {
                updateFilter("result", event.currentTarget.value);
              }}
            >
              <option value="">All results</option>
              <option value="detected">Detected</option>
              <option value="missed">Missed</option>
              <option value="error">Error</option>
              <option value="not_supported">Not supported</option>
            </SelectField>
            <SelectField
              label="Verifier"
              value={verifierFilter}
              onChange={(event) => {
                updateFilter("verifier", event.currentTarget.value);
              }}
            >
              <option value="">All verifiers</option>
              {(verifiers.data?.verifiers ?? []).map((verifier) => (
                <option key={verifier.key} value={verifier.key}>
                  {verifier.display_name}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="Mutation"
              value={mutationFilter}
              onChange={(event) => {
                updateFilter("mutation", event.currentTarget.value);
              }}
            >
              <option value="">All mutations</option>
              {MUTATION_IDS.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="Status"
              value={statusFilter}
              onChange={(event) => {
                updateFilter("status", event.currentTarget.value);
              }}
            >
              <option value="">All statuses</option>
              <option value="finished">Finished</option>
              <option value="queued">Queued</option>
              <option value="running">Running</option>
              <option value="pending">Pending</option>
              <option value="awaiting_manual">Awaiting manual</option>
              <option value="awaiting_import">Awaiting import</option>
            </SelectField>
          </div>

          {actionError === null ? null : (
            <p role="alert" className="type-body-sm text-primary">
              {actionError}
            </p>
          )}

          {stripRuns.length === 0 ? null : (
            <PageSection title="Run timeline">
              <RunStrip label="Finished runs in time order" runs={stripRuns} />
            </PageSection>
          )}

          {runs.data.items.length === 0 ? (
            <EmptyState
              title="No runs match these filters."
              description="Clear a filter or run another mutation."
              action={
                <Button
                  variant="secondary"
                  onClick={() => {
                    setSearchParams({}, { replace: true });
                  }}
                >
                  Clear filters
                </Button>
              }
            />
          ) : (
            <DataTable
              caption={`Runs (${String(runs.data.total)})`}
              columns={columns}
              data={runs.data.items}
              getRowId={(row) => String(row.id)}
              getRowLabel={(row) => `run ${String(row.id)}`}
              renderExpandedRow={(row) => (
                <ExpandedRunDetail
                  run={row}
                  onUpdated={() => {
                    void queryClient.invalidateQueries({ queryKey: ["runs"] });
                  }}
                />
              )}
            />
          )}
        </>
      )}
    </Page>
  );
}

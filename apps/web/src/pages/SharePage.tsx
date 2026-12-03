import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import * as api from "../api/endpoints";
import { queryKeys, useCatalog, useMe } from "../api/queries";
import type { MutationId, RunOut, SignatureForm } from "../api/types";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { CoverageMatrix } from "../components/coverage/CoverageMatrix";
import { Page, PageSection } from "../components/page/Page";
import { ProfileControls } from "../components/page/ProfileControls";
import { errorDetail } from "../components/page/SignInPrompt";
import { Button } from "../components/ui/Button";
import { DataTable, dataTableColumnHelper } from "../components/ui/DataTable";
import { StatusMark } from "../components/ui/StatusMark";
import { EmptyState, LoadingState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { formatTimestamp } from "../lib/time";

/** Alphabet and length of share tokens (secrets.token_urlsafe; the API accepts 20 to 128). */
const SHARE_TOKEN = /^[A-Za-z0-9_-]{20,128}$/;

const SIGNATURE_PARAM = "signature";

/**
 * Reads the share token from the URL fragment (`/share#<token>`). Browsers never
 * send the fragment to a server, so the token reaches no web server log; the
 * API receives it as the `token` query parameter, which it does not log.
 */
export function readShareToken(hash: string): string | null {
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  let token: string;
  try {
    token = decodeURIComponent(raw);
  } catch {
    return null;
  }
  return SHARE_TOKEN.test(token) ? token : null;
}

const runHelper = dataTableColumnHelper<RunOut>();

/**
 * A run set opened through a share link, read-only (PRD F8). The token is a
 * credential and is never shown on the page.
 */
export function SharePage() {
  const token = readShareToken(useLocation().hash);
  const { algorithm } = useHashAlgorithm();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const signatureForm: SignatureForm = searchParams.get(SIGNATURE_PARAM) === "raw" ? "raw" : "cms";
  const [rerunMessage, setRerunMessage] = useState<string | null>(null);

  const me = useMe();
  const catalog = useCatalog(algorithm, signatureForm);

  const shared = useQuery({
    queryKey: queryKeys.sharedRunSet(token ?? ""),
    queryFn: ({ signal }) => api.getSharedRunSet(token ?? "", signal),
    enabled: token !== null,
    retry: false,
  });

  const hasShared = shared.data?.run_set !== undefined;

  const matrix = useQuery({
    queryKey: queryKeys.sharedMatrix(token ?? "", algorithm, signatureForm),
    queryFn: ({ signal }) => api.getSharedMatrix(token ?? "", algorithm, signatureForm, signal),
    enabled: token !== null && hasShared,
    retry: false,
  });

  const runs = useQuery({
    queryKey: queryKeys.sharedRuns(token ?? ""),
    queryFn: ({ signal }) => api.listSharedRuns(token ?? "", { limit: 100 }, signal),
    enabled: token !== null && hasShared,
    retry: false,
  });

  const rerun = useMutation({
    mutationFn: (runId: number) => api.rerunSharedRun(token ?? "", runId),
    onSuccess: (created) => {
      setRerunMessage(`Queued re-run #${String(created.id)}.`);
      if (token !== null) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.sharedRuns(token) });
        void queryClient.invalidateQueries({ queryKey: queryKeys.sharedRunSet(token) });
      }
    },
    onError: (error) => {
      setRerunMessage(errorDetail(error));
    },
  });

  const titles: Partial<Record<MutationId, string>> = {};
  for (const entry of catalog.data?.entries ?? []) {
    titles[entry.id] = entry.title;
  }

  const canRerun = shared.data?.allow_rerun === true && me.data?.signed_in === true;

  const baseColumns = runHelper.columns([
    runHelper.accessor("catalog_id", { header: "Mutation", meta: { mono: true } }),
    runHelper.display({
      id: "verifier",
      header: "Verifier",
      cell: (info) =>
        `${info.row.original.verifier.display_name} ${info.row.original.verifier.version}`,
    }),
    runHelper.display({
      id: "outcome",
      header: "Result",
      cell: (info) => {
        const row = info.row.original;
        if (row.baseline_verdict !== null) {
          return <StatusMark baseline={row.baseline_verdict} size="sm" />;
        }
        if (row.result !== null) return <StatusMark result={row.result} size="sm" />;
        return (
          <span className="type-label-sm text-secondary">{row.status.replaceAll("_", " ")}</span>
        );
      },
    }),
    runHelper.accessor("finished_at", {
      header: "Finished",
      meta: { mono: true },
      cell: (info) => {
        const value = info.getValue();
        return value === null ? "—" : formatTimestamp(value);
      },
    }),
  ]);
  const rerunColumns = runHelper.columns([
    ...baseColumns,
    runHelper.display({
      id: "rerun",
      header: "Actions",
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
  const columns = canRerun ? rerunColumns : baseColumns;

  return (
    <Page
      eyebrow="Read-only"
      title="Shared run set"
      description={
        !hasShared || shared.data === undefined
          ? "A run set shared by link. You can read every result and re-run one run."
          : `${shared.data.run_set.name} · ${HASH_ALGORITHM_LABELS[algorithm]} · ${signatureForm}`
      }
      actions={
        token === null ? undefined : (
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
        )
      }
    >
      {token === null ? (
        <EmptyState
          title="This share link is incomplete."
          description="Open the full link you were given. The part after the # sign identifies the run set."
        />
      ) : shared.isPending ? (
        <LoadingState label="Loading shared run set." />
      ) : !hasShared || shared.data === undefined ? (
        <EmptyState
          title="No shared results to show."
          description="The coverage matrix of the shared run set appears here."
        />
      ) : (
        <>
          {matrix.isPending || matrix.data === undefined ? (
            <LoadingState label="Loading shared coverage matrix." />
          ) : (
            <CoverageMatrix
              caption={`Shared coverage matrix, ${HASH_ALGORITHM_LABELS[algorithm]}, ${signatureForm}`}
              matrix={matrix.data}
              verifiers={shared.data.run_set.plan.verifiers}
              mutationTitles={titles}
            />
          )}

          {rerunMessage === null ? null : (
            <p role="status" className="type-body-sm text-primary">
              {rerunMessage}
            </p>
          )}

          {runs.data !== undefined && runs.data.items.length > 0 ? (
            <PageSection title="Runs">
              <DataTable
                caption={`Shared runs (${String(runs.data.total)})`}
                columns={columns}
                data={runs.data.items}
                getRowId={(row) => String(row.id)}
              />
            </PageSection>
          ) : null}
        </>
      )}
    </Page>
  );
}

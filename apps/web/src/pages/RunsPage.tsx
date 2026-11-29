import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { catalogTitles } from "../api/mutations";
import {
  activeRunCount,
  statusCount,
  useMutationCatalog,
  useRunSets,
  useVerifiers,
  type RunSetOut,
} from "../api/run-sets";
import { isActive, needsSignIn, useRuns, type RunFilters, type RunOut } from "../api/runs";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { SessionGate } from "../components/account/SessionGate";
import { SignedOutState } from "../components/account/SignedOutState";
import { Page, PageSection } from "../components/page/Page";
import { ImportPanel } from "../components/runs/ImportPanel";
import { LiveStatus } from "../components/runs/LiveStatus";
import { RunDetail } from "../components/runs/RunDetail";
import {
  RUN_PARAM,
  RunFilterBar,
  hasFilters,
  parseOpenRun,
  parseRunFilters,
  writeRunFilters,
} from "../components/runs/RunFilterBar";
import { RunsTable } from "../components/runs/RunsTable";
import { errorText, runFlags, verifierLabel } from "../components/runs/run-format";
import { Button } from "../components/ui/Button";
import { RunStrip, type RunStripRun } from "../components/ui/RunStrip";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";

/**
 * Finished runs for the run strip: a mutation run with its result, a baseline
 * run (M12) with its verdict, so every finished run appears in time order.
 */
function stripRuns(runs: readonly RunOut[]): RunStripRun[] {
  return runs.flatMap((run): RunStripRun[] => {
    if (run.finished_at === null) return [];
    const flags = runFlags(run).map((flag) => flag.toLowerCase());
    const common = {
      id: String(run.id),
      finishedAt: run.finished_at,
      description: [
        `Run ${String(run.id)}, ${run.catalog_id} on ${verifierLabel(run.verifier)}`,
        ...flags,
      ].join(", "),
    };
    if (run.baseline_verdict !== null) return [{ ...common, baseline: run.baseline_verdict }];
    if (run.result !== null) return [{ ...common, result: run.result }];
    return [];
  });
}

/** What a visitor reads here, and what a session that expired meanwhile shows. */
const VISITOR = {
  title: "Sign in to see your runs.",
  description:
    "A run is one verifier executed once on one mutated container; this page lists your runs with their results and manifests.",
  work: "Once signed in, you filter your runs, open each manifest, record the results of manual verifiers and import manifests made outside the service.",
  next: "/runs",
} as const;

/** Run sets with runs waiting for an import, as buttons that open their import section. */
function AwaitingImports({
  runSets,
  onOpen,
}: {
  runSets: readonly RunSetOut[];
  onOpen: (runSetId: number) => void;
}) {
  if (runSets.length === 0) return null;
  return (
    <div className="flex flex-col gap-sm">
      <p className="type-body-md text-primary">
        Some runs wait for a manifest made outside the service. Choose a run set to import them.
      </p>
      <ul className="flex flex-wrap gap-sm">
        {runSets.map((runSet) => (
          <li key={runSet.id}>
            <Button
              variant="secondary"
              onClick={() => {
                onOpen(runSet.id);
              }}
            >
              Import into {runSet.name} ({String(statusCount(runSet, "awaiting_import"))})
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function RunsBody() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => parseRunFilters(params), [params]);
  const { algorithm } = useHashAlgorithm();
  const runs = useRuns(filters);
  const runSets = useRunSets({ limit: 200, offset: 0 });
  const verifiers = useVerifiers();
  const catalog = useMutationCatalog({ hash_algorithm: algorithm, signature_form: "cms" });
  const titles = useMemo(() => catalogTitles(catalog.data), [catalog.data]);

  const setFilters = useCallback(
    (next: RunFilters) => {
      setParams(
        (current) => {
          // New filters show another list, so the run a link opened no longer applies.
          const written = writeRunFilters(current, next);
          written.delete(RUN_PARAM);
          return written;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  const openImport = useCallback(
    (runSetId: number) => {
      setFilters({ runSetId });
    },
    [setFilters],
  );

  const allRunSets = useMemo(() => runSets.data?.items ?? [], [runSets.data]);
  // ADR 0006: while this page is open it processes the queued runs of the run
  // sets it shows (the filtered one, or every own run set with queued runs).
  const processed = allRunSets
    .filter((runSet) => !runSet.is_demo && activeRunCount(runSet) > 0)
    .filter((runSet) => filters.runSetId === undefined || runSet.id === filters.runSetId)
    .map((runSet) => ({ id: runSet.id, name: runSet.name }));

  const selectedRunSet =
    filters.runSetId === undefined
      ? undefined
      : allRunSets.find((runSet) => runSet.id === filters.runSetId);
  const importable = allRunSets.filter((runSet) => statusCount(runSet, "awaiting_import") > 0);
  const activeRuns = runs.runs.filter((run) => isActive(run.status));
  const strip = stripRuns(runs.runs);

  // A link to one run (a coverage matrix cell, PRD F8) opens its row once:
  // later pages load until the run is found, then its detail opens, scrolls
  // into view and its disclosure button takes the focus.
  const openRunId = parseOpenRun(params);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set());
  const [linkedRun, setLinkedRun] = useState<number | undefined>(undefined);
  const openRunLoaded = openRunId !== undefined && runs.runs.some((run) => run.id === openRunId);
  if (openRunId === undefined && linkedRun !== undefined) {
    setLinkedRun(undefined);
  } else if (openRunId !== undefined && openRunLoaded && linkedRun !== openRunId) {
    setLinkedRun(openRunId);
    setExpanded((current) => new Set(current).add(String(openRunId)));
  }
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = runs;
  useEffect(() => {
    if (openRunId === undefined || openRunLoaded) return;
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [fetchNextPage, hasNextPage, isFetchingNextPage, openRunId, openRunLoaded]);
  const openRunMissing =
    openRunId !== undefined &&
    runs.data !== undefined &&
    !openRunLoaded &&
    !hasNextPage &&
    !isFetchingNextPage;

  const renderDetail = useCallback(
    (run: RunOut) => <RunDetail run={run} onOpenImport={openImport} />,
    [openImport],
  );

  let body;
  const signedOut = runs.isError && needsSignIn(runs.error);
  // A failed refresh or "Show more runs" keeps the runs already shown.
  const laterError = runs.data !== undefined && runs.isError ? errorText(runs.error) : null;

  if (runs.data === undefined && runs.isError && signedOut) {
    body = <SignedOutState {...VISITOR} />;
  } else if (runs.data === undefined && runs.isError) {
    body = (
      <ErrorState
        step="Loading runs"
        detail={errorText(runs.error)}
        retryLabel="Load runs again"
        onRetry={() => {
          void runs.refetch();
        }}
      />
    );
  } else if (runs.data === undefined) {
    body = <LoadingState label="Loading runs" />;
  } else if (runs.runs.length === 0 && hasFilters(filters)) {
    body = (
      <EmptyState
        title="No runs match these filters."
        description="Clear the filters to see every run of your account."
        action={
          <Button
            variant="secondary"
            onClick={() => {
              setFilters({});
            }}
          >
            Clear filters
          </Button>
        }
      />
    );
  } else if (runs.runs.length === 0) {
    body = (
      <EmptyState
        title="No runs yet."
        description="Run a mutation to see results here."
        action={
          <Button asChild variant="primary">
            <Link to="/mutations">Run mutation</Link>
          </Button>
        }
      />
    );
  } else {
    body = (
      <>
        <PageSection title="In time order">
          {strip.length === 0 ? (
            <p className="type-body-sm text-secondary">No finished run yet.</p>
          ) : (
            <RunStrip label="Finished runs in time order" runs={strip} />
          )}
          <p className="type-body-sm text-secondary">
            Baseline runs (M12) record a verdict instead of a result: Valid, Invalid or Error.
          </p>
        </PageSection>
        <section aria-label="Run list" className="flex min-w-0 flex-col gap-sm">
          {openRunMissing ? (
            <p role="status" className="type-body-sm text-primary">
              Run {String(openRunId)} is not among these runs. Clear the filters to look for it.
            </p>
          ) : null}
          <p className="type-label-sm text-secondary">
            Showing {String(runs.runs.length)} of {String(runs.total)} runs, newest first.
          </p>
          <RunsTable
            runs={runs.runs}
            mutationTitles={titles}
            renderDetail={renderDetail}
            expandedRunIds={expanded}
            onExpandedChange={setExpanded}
            focusRunId={linkedRun === undefined ? undefined : String(linkedRun)}
          />
          {runs.hasNextPage ? (
            <div>
              <Button
                variant="secondary"
                disabled={runs.isFetchingNextPage}
                onClick={() => {
                  void runs.fetchNextPage();
                }}
              >
                Show more runs
              </Button>
            </div>
          ) : null}
          {laterError === null ? null : (
            <p role="alert" className="type-body-sm text-primary">
              {runs.isFetchNextPageError
                ? "Loading more runs failed"
                : "Refreshing the runs failed"}
              : {laterError}
            </p>
          )}
        </section>
      </>
    );
  }

  return (
    <>
      {signedOut ? null : (
        <RunFilterBar
          filters={filters}
          onChange={setFilters}
          verifiers={verifiers.data?.verifiers ?? []}
          runSets={allRunSets}
          mutationTitles={titles}
        />
      )}
      {signedOut ? null : (
        <LiveStatus
          activeRuns={activeRuns.length}
          outsideRunSets={activeRuns.filter((run) => run.run_set_id === null).length}
          runSets={processed}
        />
      )}
      {selectedRunSet !== undefined && statusCount(selectedRunSet, "awaiting_import") > 0 ? (
        <ImportPanel runSet={selectedRunSet} />
      ) : selectedRunSet === undefined && !signedOut ? (
        <AwaitingImports runSets={importable} onOpen={openImport} />
      ) : null}
      {body}
    </>
  );
}

/** Runs page (PRD F7): filters, the run strip, the table with details, imports. */
export function RunsPage() {
  return (
    <Page
      title="Runs"
      description="One verifier executed once on one mutated container. Filter by result, baseline verdict, verifier, mutation and run set."
    >
      <SessionGate
        signInTitle={VISITOR.title}
        signInDescription={VISITOR.description}
        signInWork={VISITOR.work}
        next={VISITOR.next}
      >
        {() => <RunsBody />}
      </SessionGate>
    </Page>
  );
}

import { useCallback, useMemo, useState } from "react";
import { Link, useLocation } from "react-router";
import { signInPagePath, signedInUser, useMe } from "../api/account";
import { describeApiError, isApiError } from "../api/client";
import {
  activeRunCount,
  downloadSharedAttachment,
  planHasProfile,
  sharedExports,
  sharedRerunErrorMessage,
  sharedRerunRefusal,
  useMutationCatalog,
  useRerunSharedRun,
  useSharedMatrix,
  useSharedRun,
  useSharedRunSet,
  useSharedRuns,
  useVerifiers,
  type RunOut,
  type SharedRunFilters,
  type SharedRunSetOut,
  type VerifierOut,
} from "../api/run-sets";
import type { MutationId } from "../api/types";
import { HASH_PARAM, useHashAlgorithm } from "../app/hash-algorithm";
import { Page, PageSection } from "../components/page/Page";
import { ProfileControls } from "../components/page/ProfileControls";
import { ExportButtons } from "../components/run-sets/ExportButtons";
import { MatrixView, catalogTitles } from "../components/run-sets/MatrixView";
import {
  RUN_PARAM,
  SIGNATURE_FORM_LABELS,
  hrefWith,
  planForms,
  profileLabel,
  useSelectedRun,
  useSignatureForm,
} from "../components/run-sets/profile";
import { RunDetailPanel, RunDetailView } from "../components/runs/RunDetail";
import { RunFilterBar, hasFilters } from "../components/runs/RunFilterBar";
import { RunsTable } from "../components/runs/RunsTable";
import { errorText, verifierLabel } from "../components/runs/run-format";
import { RunSetStatus } from "../components/run-sets/RunSetStatus";
import { Button } from "../components/ui/Button";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";

/** Alphabet and length of share tokens (secrets.token_urlsafe; the API accepts 20 to 128). */
const SHARE_TOKEN = /^[A-Za-z0-9_-]{20,128}$/;

/**
 * Reads the share token from the URL fragment (`/share#<token>`). Browsers never
 * send the fragment to a server, so the token reaches no web server log; the
 * API receives it only in the X-Share-Token request header, never in a URL.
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

type MutationTitles = Readonly<Partial<Record<MutationId, string>>>;

/**
 * The re-runs queued from this page, by the run they re-ran: the new run, or
 * null when the API said this link already re-ran it (rerun_exists). Each run
 * can be re-run once per link, so a run listed here offers no Re-run again.
 */
type LinkReruns = ReadonlyMap<number, RunOut | null>;

interface RerunContext {
  token: string;
  allowRerun: boolean;
  verifiers: readonly VerifierOut[] | undefined;
  reruns: LinkReruns;
  onRerun: (runId: number, rerun: RunOut | null) => void;
}

/**
 * "Re-run" for one run of the shared run set, only where the API would accept
 * it: the link allows re-runs, the examiner is signed in, the owner requested
 * the run, its verifier runs in the service and this page has not re-run it.
 */
function SharedRerun({ run, context }: { run: RunOut; context: RerunContext }) {
  const location = useLocation();
  const me = useMe();
  const rerun = useRerunSharedRun(context.token);

  if (!context.allowRerun) {
    return (
      <p className="type-body-sm text-secondary">
        This share link does not allow re-runs; the run set is read-only.
      </p>
    );
  }
  const refusal = sharedRerunRefusal(run, context.verifiers);
  if (refusal === "examiner_rerun") {
    return (
      <p className="type-body-sm text-secondary">
        This run is a re-run requested through a share link. Only the owner&apos;s runs can be
        re-run here
        {run.rerun_of_id === null ? (
          "."
        ) : (
          <>
            ; open{" "}
            <Link
              to={hrefWith(location, { [RUN_PARAM]: String(run.rerun_of_id) })}
              className="text-primary underline underline-offset-2"
            >
              run {String(run.rerun_of_id)}
            </Link>{" "}
            to re-run the original.
          </>
        )}
      </p>
    );
  }
  if (refusal === "not_in_service") {
    return (
      <p className="type-body-sm text-secondary">
        Runs of {verifierLabel(run.verifier)} are recorded by the owner, by hand or by import, so
        they cannot be re-run through a share link.
      </p>
    );
  }
  const previous = context.reruns.get(run.id);
  if (previous !== undefined) {
    return (
      <p role="status" className="type-body-sm text-primary">
        {previous === null
          ? "This run was already re-run through this share link; each run can be re-run once per link. The re-run is listed under Runs."
          : `Re-run queued as run ${String(previous.id)}. The minute schedule processes it; it is listed under Runs, next to run ${String(run.id)}. The matrix keeps the owner's run.`}
      </p>
    );
  }
  if (signedInUser(me.data) === null) {
    return (
      <div className="flex flex-col items-start gap-sm">
        <p className="type-body-sm text-secondary">
          This link allows a signed-in examiner to re-run each of the owner&apos;s runs once. Sign
          in, then open the share link again; the link itself is not passed through the sign-in.
        </p>
        <Button asChild variant="secondary">
          <Link to={signInPagePath("/share")}>Sign in</Link>
        </Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col items-start gap-sm">
      <p className="type-body-sm text-secondary">
        A re-run appends a new run to the shared run set, attributed to your account and counted
        against your quota. It is listed under Runs and never replaces the owner&apos;s matrix cell.
      </p>
      <Button
        disabled={rerun.isPending}
        onClick={() => {
          rerun.mutate(run.id, {
            onSuccess: (created) => {
              context.onRerun(run.id, created);
            },
            onError: (error) => {
              if (isApiError(error, 409, "rerun_exists")) context.onRerun(run.id, null);
            },
          });
        }}
      >
        Re-run
      </Button>
      <p role="status" className="type-body-sm text-primary">
        {rerun.isPending ? `Queueing a re-run of run ${String(run.id)}.` : null}
      </p>
      {rerun.isError && !isApiError(rerun.error, 409, "rerun_exists") ? (
        <p role="alert" className="type-body-md text-primary">
          Re-run failed. {sharedRerunErrorMessage(rerun.error)}
        </p>
      ) : null}
    </div>
  );
}

/** One run of the shared run list, opened in place: its manifest, evidence and Re-run. */
function SharedRunDetail({
  runId,
  mutationTitles,
  context,
}: {
  runId: number;
  mutationTitles: MutationTitles;
  context: RerunContext;
}) {
  const detail = useSharedRun(context.token, runId);
  if (detail.isPending) return <LoadingState label={`Loading run ${String(runId)}.`} />;
  if (detail.isError) {
    return (
      <ErrorState
        step={`Loading run ${String(runId)}`}
        detail={describeApiError(detail.error)}
        retryLabel="Load run again"
        onRetry={() => {
          void detail.refetch();
        }}
      />
    );
  }
  return (
    <div className="flex min-w-0 flex-col gap-md">
      <RunDetailView
        run={detail.data}
        mutationTitles={mutationTitles}
        downloadAttachment={(id) => downloadSharedAttachment(context.token, id)}
      />
      <SharedRerun run={detail.data} context={context} />
    </div>
  );
}

/**
 * Every run of the shared run set, newest first, examiners' re-runs included:
 * they are listed here next to the original and never become matrix cells.
 */
function SharedRunList({
  mutationTitles,
  context,
}: {
  mutationTitles: MutationTitles;
  context: RerunContext;
}) {
  const [filters, setFilters] = useState<SharedRunFilters>({});
  const runs = useSharedRuns(context.token, filters);
  const renderDetail = useCallback(
    (run: RunOut) => (
      <SharedRunDetail runId={run.id} mutationTitles={mutationTitles} context={context} />
    ),
    [context, mutationTitles],
  );
  // A failed refresh or "Show more runs" keeps the runs already shown.
  const laterError = runs.data !== undefined && runs.isError ? errorText(runs.error) : null;

  let body;
  if (runs.data === undefined && runs.isError) {
    body = (
      <ErrorState
        step="Loading the runs"
        detail={errorText(runs.error)}
        retryLabel="Load runs again"
        onRetry={() => {
          void runs.refetch();
        }}
      />
    );
  } else if (runs.data === undefined) {
    body = <LoadingState label="Loading the runs." />;
  } else if (runs.runs.length === 0) {
    body = hasFilters(filters) ? (
      <EmptyState
        title="No runs match these filters."
        description="Clear the filters to see every run of this run set."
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
    ) : (
      <EmptyState
        title="No runs in this run set yet."
        description="Runs appear here as the owner starts them and the queue processes them."
      />
    );
  } else {
    body = (
      <>
        <p className="type-label-sm text-secondary">
          Showing {String(runs.runs.length)} of {String(runs.total)} runs, newest first.
        </p>
        <RunsTable
          runs={runs.runs}
          mutationTitles={mutationTitles}
          renderDetail={renderDetail}
          caption="Runs of the shared run set"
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
            {runs.isFetchNextPageError ? "Loading more runs failed" : "Refreshing the runs failed"}:{" "}
            {laterError}
          </p>
        )}
      </>
    );
  }

  return (
    <PageSection title="Runs">
      <p className="max-w-[72ch] type-body-md text-secondary">
        Every run of this run set, newest first. Re-runs requested through a share link are listed
        here next to the original run; the matrix keeps the owner&apos;s runs.
      </p>
      <RunFilterBar
        filters={filters}
        onChange={setFilters}
        verifiers={context.verifiers ?? []}
        mutationTitles={mutationTitles}
      />
      {body}
    </PageSection>
  );
}

function SharedRunSetView({ token, shared }: { token: string; shared: SharedRunSetOut }) {
  const location = useLocation();
  const { algorithm } = useHashAlgorithm();
  const runSet = shared.run_set;
  const [signatureForm] = useSignatureForm(planForms(runSet.plan));
  const profile = { hash_algorithm: algorithm, signature_form: signatureForm };
  const inPlan = planHasProfile(runSet.plan, profile);
  const waiting = activeRunCount(runSet) > 0;
  const matrix = useSharedMatrix(token, profile, inPlan, waiting);
  const catalog = useMutationCatalog(profile);
  const titles = useMemo(() => catalogTitles(catalog.data), [catalog.data]);
  const selectedRun = useSelectedRun();
  const run = useSharedRun(token, selectedRun);
  const verifiers = useVerifiers();
  const [reruns, setReruns] = useState<LinkReruns>(() => new Map());
  const onRerun = useCallback((runId: number, created: RunOut | null) => {
    setReruns((current) => {
      // A second Re-run of the same run (the panel and its row) answers rerun_exists;
      // the run queued by the first one stays the one this page names.
      const known = current.get(runId);
      if (created === null && known !== undefined && known !== null) return current;
      return new Map(current).set(runId, created);
    });
  }, []);
  const context = useMemo<RerunContext>(
    () => ({
      token,
      allowRerun: shared.allow_rerun,
      verifiers: verifiers.data?.verifiers,
      reruns,
      onRerun,
    }),
    [onRerun, reruns, shared.allow_rerun, token, verifiers.data],
  );
  const download = useCallback((runId: number) => downloadSharedAttachment(token, runId), [token]);

  return (
    <>
      <p className="type-body-md text-primary">
        Read-only.{" "}
        {shared.allow_rerun
          ? "A signed-in examiner may re-run each of the owner's runs once through this link."
          : "This link does not allow re-runs."}
      </p>
      <RunSetStatus runSet={runSet} />
      <EngravedDivider />
      {inPlan ? (
        <MatrixView
          matrix={matrix}
          profile={profile}
          mutationTitles={titles}
          skipped={runSet.plan.skipped}
          runHref={(runId) => hrefWith(location, { [RUN_PARAM]: String(runId) })}
          selectedRunId={selectedRun}
        />
      ) : (
        <EmptyState
          title={`This run set has no ${profileLabel(profile)} profile.`}
          description="Choose one of the profiles it was created with."
          action={
            <ul className="flex flex-wrap gap-sm">
              {runSet.plan.profiles.map((planned) => (
                <li key={`${planned.hash_algorithm}:${planned.signature_form}`}>
                  <Button asChild variant="secondary">
                    <Link
                      to={hrefWith(location, {
                        [HASH_PARAM]: planned.hash_algorithm,
                        signature: planned.signature_form,
                      })}
                    >
                      Open {profileLabel(planned)}
                    </Link>
                  </Button>
                </li>
              ))}
            </ul>
          }
        />
      )}
      {selectedRun === null ? null : (
        <RunDetailPanel
          runId={selectedRun}
          run={run}
          closeHref={hrefWith(location, { [RUN_PARAM]: null })}
          mutationTitles={titles}
          downloadAttachment={download}
          actions={run.data === undefined ? null : <SharedRerun run={run.data} context={context} />}
        />
      )}
      <SharedRunList mutationTitles={titles} context={context} />
      <PageSection title="Export">
        <ExportButtons target={sharedExports(token, runSet.id)} />
      </PageSection>
    </>
  );
}

/**
 * A run set opened through a share link, read-only (PRD F8). The token is a
 * credential: it stays in the fragment, is sent only in the X-Share-Token
 * header and is never shown on the page.
 */
export function SharePage() {
  const location = useLocation();
  const token = readShareToken(location.hash);
  const { algorithm } = useHashAlgorithm();
  const shared = useSharedRunSet(token ?? "", token !== null);
  const [signatureForm, setSignatureForm] = useSignatureForm(
    shared.data === undefined ? undefined : planForms(shared.data.run_set.plan),
  );

  let body;
  if (token === null) {
    body = (
      <EmptyState
        title="This share link is incomplete."
        description="Open the full link you were given. The part after the # sign identifies the run set."
      />
    );
  } else if (shared.isPending) {
    body = <LoadingState label="Opening the shared run set." />;
  } else if (shared.isError) {
    body = isApiError(shared.error, 404) ? (
      <EmptyState
        title="This share link does not exist or has been revoked."
        description="Ask the run set's owner for a new link."
      />
    ) : (
      <ErrorState
        step="Opening the shared run set"
        detail={describeApiError(shared.error)}
        retryLabel="Open run set again"
        onRetry={() => {
          void shared.refetch();
        }}
      />
    );
  } else {
    body = <SharedRunSetView token={token} shared={shared.data} />;
  }

  return (
    <Page
      eyebrow="Read-only"
      title="Shared run set"
      description={
        <>
          {shared.data === undefined ? "A run set shared by link" : shared.data.run_set.name} ·{" "}
          {HASH_ALGORITHM_LABELS[algorithm]} · {SIGNATURE_FORM_LABELS[signatureForm]}
        </>
      }
      actions={
        token === null ? undefined : (
          <ProfileControls signature={{ value: signatureForm, onValueChange: setSignatureForm }} />
        )
      }
    >
      {body}
    </Page>
  );
}

import { useNavigate, useParams, Link, useLocation } from "react-router";
import { signedInUser, useMe } from "../api/account";
import { withQuery } from "../api/query-keys";
import {
  activeRunCount,
  planHasProfile,
  runSetExports,
  statusCount,
  useDeleteRunSet,
  useMutationCatalog,
  useRunSet,
  useRunSetMatrix,
  useRunSetProcessing,
  type MatrixOut,
  type Profile,
  type RunSetOut,
} from "../api/run-sets";
import type { SignatureForm } from "../api/types";
import { HASH_PARAM, useHashAlgorithm } from "../app/hash-algorithm";
import { ConfirmAction } from "../components/account/ConfirmAction";
import { SessionGate } from "../components/account/SessionGate";
import { Page, PageSection } from "../components/page/Page";
import { ProfileControls } from "../components/page/ProfileControls";
import { CreateRunSetForm } from "../components/run-sets/CreateRunSetForm";
import { ExportButtons } from "../components/run-sets/ExportButtons";
import { ManifestImportPanel } from "../components/run-sets/ManifestImportPanel";
import { MatrixView, catalogTitles } from "../components/run-sets/MatrixView";
import { PlanSummary } from "../components/run-sets/PlanSummary";
import {
  SIGNATURE_FORM_LABELS,
  SIGNATURE_PARAM,
  hrefWith,
  parseId,
  planForms,
  profileLabel,
  useSignatureForm,
} from "../components/run-sets/profile";
import { RunSetList } from "../components/run-sets/RunSetList";
import { RunSetStatus } from "../components/run-sets/RunSetStatus";
import { ShareLinksPanel } from "../components/run-sets/ShareLinksPanel";
import { Button } from "../components/ui/Button";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { describeApiError, isApiError } from "../api/client";

/** /coverage: the signed-in user's run sets and the form that creates one (PRD F8). */
export function CoverageIndexPage() {
  const navigate = useNavigate();
  const { algorithm } = useHashAlgorithm();
  const search = `?${HASH_PARAM}=${algorithm}`;
  return (
    <Page
      title="Coverage"
      description="Your run sets, each with a coverage matrix: mutations as rows, verifiers as columns, one result per cell."
    >
      <SessionGate
        signInTitle="Sign in to see your run sets."
        signInDescription="A run set applies every chosen mutation to a source container and runs every chosen verifier; its coverage matrix shows which verifier detected which mutation."
        signInWork="Once signed in, you create run sets here, read their coverage matrices, export them and share them by link."
        next="/coverage"
      >
        {() => (
          <>
            <PageSection title="Your run sets">
              <RunSetList search={search} />
            </PageSection>
            <CreateRunSetForm
              onCreated={(runSet) => {
                void navigate({ pathname: `/coverage/${String(runSet.id)}`, search });
              }}
            />
          </>
        )}
      </SessionGate>
    </Page>
  );
}

/** Links from a matrix cell to the Runs page, filtered to that cell's runs. */
function runsPageHref(runSetId: number, matrix: MatrixOut | undefined, algorithm: string) {
  const cells = new Map((matrix?.cells ?? []).map((cell) => [cell.run_id, cell]));
  return (runId: number) => {
    const cell = cells.get(runId);
    return withQuery("/runs", {
      [HASH_PARAM]: algorithm,
      run_set: runSetId,
      mutation: cell?.mutation,
      verifier: cell?.verifier,
      run: runId,
    });
  };
}

/** The chosen profile is not in the plan: say so and link to the profiles that are. */
function ProfileNotInPlan({ runSet, profile }: { runSet: RunSetOut; profile: Profile }) {
  const location = useLocation();
  return (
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
                    [SIGNATURE_PARAM]: planned.signature_form,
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
  );
}

function RunSetDetail({ runSet, profile }: { runSet: RunSetOut; profile: Profile }) {
  const navigate = useNavigate();
  const inPlan = planHasProfile(runSet.plan, profile);
  const matrix = useRunSetMatrix(runSet.id, profile, inPlan);
  const catalog = useMutationCatalog(profile);
  const processing = useRunSetProcessing(runSet.id, activeRunCount(runSet) > 0);
  const remove = useDeleteRunSet();

  return (
    <>
      <RunSetStatus runSet={runSet} processing={processing} />
      <EngravedDivider />
      {inPlan ? (
        <MatrixView
          matrix={matrix}
          profile={profile}
          mutationTitles={catalogTitles(catalog.data)}
          skipped={runSet.plan.skipped}
          runHref={runsPageHref(runSet.id, matrix.data, profile.hash_algorithm)}
        />
      ) : (
        <ProfileNotInPlan runSet={runSet} profile={profile} />
      )}
      <EngravedDivider />
      <PageSection title="Export">
        <p className="type-body-md text-secondary">
          CSV has one row per finished run; JSON holds the run set with every manifest. Both carry a
          result and a baseline verdict column; exactly one is set per run.
        </p>
        <ExportButtons target={runSetExports(runSet.id)} />
      </PageSection>
      <PageSection title="Share links">
        <ShareLinksPanel runSetId={runSet.id} />
      </PageSection>
      {statusCount(runSet, "awaiting_import") > 0 ? (
        <PageSection title="Imported runs">
          <ManifestImportPanel
            runSetId={runSet.id}
            sources={runSet.plan.sources}
            sourceDownloadPath={(containerId) => `/api/containers/${String(containerId)}/download`}
          />
        </PageSection>
      ) : null}
      <PageSection title="Plan">
        <PlanSummary plan={runSet.plan} />
      </PageSection>
      <PageSection title="Delete run set">
        <p className="type-body-md text-secondary">
          Deleting a run set removes its runs and share links. Its containers and mutations stay.
        </p>
        <ConfirmAction
          label="Delete run set"
          question={`Delete the run set ${runSet.name}?`}
          description="Its runs and share links are removed now. Examiners with a share link lose access. This cannot be undone."
          cancelLabel="Keep run set"
          pending={remove.isPending}
          pendingText="Deleting the run set."
          error={remove.isError ? describeApiError(remove.error) : null}
          onConfirm={() => {
            remove.mutate(runSet.id, {
              onSuccess: () => {
                void navigate({
                  pathname: "/coverage",
                  search: `?${HASH_PARAM}=${profile.hash_algorithm}`,
                });
              },
            });
          }}
        />
      </PageSection>
    </>
  );
}

function RunSetBody({ id, signatureForm }: { id: number; signatureForm: SignatureForm }) {
  const { algorithm } = useHashAlgorithm();
  const runSet = useRunSet(id);
  if (runSet.isPending) return <LoadingState label="Loading the run set." />;
  if (runSet.isError) {
    return isApiError(runSet.error, 404) ? (
      <EmptyState
        title="No run set at this address."
        description="It does not exist, belongs to another account or was deleted."
        action={
          <Button asChild variant="secondary">
            <Link to="/coverage">Open run sets</Link>
          </Button>
        }
      />
    ) : (
      <ErrorState
        step="Loading the run set"
        detail={describeApiError(runSet.error)}
        retryLabel="Reload run set"
        onRetry={() => {
          void runSet.refetch();
        }}
      />
    );
  }
  return (
    <RunSetDetail
      runSet={runSet.data}
      profile={{ hash_algorithm: algorithm, signature_form: signatureForm }}
    />
  );
}

/** Coverage matrix of one run set (PRD F8), with export, share links and imports. */
export function CoverageMatrixPage() {
  const { runSetId = "" } = useParams();
  const id = parseId(runSetId);
  const { algorithm } = useHashAlgorithm();
  const me = useMe();
  const signedIn = signedInUser(me.data) !== null;
  const runSet = useRunSet(id ?? 0, id !== null && signedIn);
  const [signatureForm, setSignatureForm] = useSignatureForm(
    runSet.data === undefined ? undefined : planForms(runSet.data.plan),
  );

  return (
    <Page
      eyebrow="Run set"
      title="Coverage matrix"
      description={
        <>
          {runSet.data === undefined ? (
            <>
              Run set <code className="type-code-sm text-primary">{runSetId}</code>
            </>
          ) : (
            runSet.data.name
          )}{" "}
          · {HASH_ALGORITHM_LABELS[algorithm]} · {SIGNATURE_FORM_LABELS[signatureForm]}
        </>
      }
      actions={
        <ProfileControls signature={{ value: signatureForm, onValueChange: setSignatureForm }} />
      }
    >
      {id === null ? (
        <EmptyState
          title="No run set at this address."
          description="Run set addresses end in a whole number. Open a run set from the coverage page."
          action={
            <Button asChild variant="secondary">
              <Link to="/coverage">Open run sets</Link>
            </Button>
          }
        />
      ) : (
        <SessionGate
          signInTitle="Sign in to open this run set."
          signInDescription="This address opens the coverage matrix of one run set; only the account that created the run set can read it here."
          signInWork="Once signed in as its owner, you read the matrix, open each run, export the run set and share it by link. An examiner opens a shared run set through its share link instead."
          next={`/coverage/${String(id)}`}
        >
          {() => <RunSetBody id={id} signatureForm={signatureForm} />}
        </SessionGate>
      )}
    </Page>
  );
}

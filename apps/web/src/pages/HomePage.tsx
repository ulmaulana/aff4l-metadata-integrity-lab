import { useId } from "react";
import { Link, useLocation } from "react-router";
import {
  DEMO_EXPORTS,
  planHasProfile,
  useDemoMatrix,
  useDemoRun,
  useDemoRunSet,
  useMutationCatalog,
  type DemoRunSetOut,
} from "../api/run-sets";
import { HASH_PARAM, useHashAlgorithm } from "../app/hash-algorithm";
import { DemoNotice, Page, PageSection } from "../components/page/Page";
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
import { RunDetailPanel } from "../components/runs/RunDetail";
import { RunSetStatus } from "../components/run-sets/RunSetStatus";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";
import { describeApiError, isApiError } from "../api/client";

function DemoMatrix({ demo }: { demo: DemoRunSetOut }) {
  const location = useLocation();
  const { algorithm } = useHashAlgorithm();
  const runSet = demo.run_set;
  const [signatureForm] = useSignatureForm(planForms(runSet.plan));
  const profile = { hash_algorithm: algorithm, signature_form: signatureForm };
  const inPlan = planHasProfile(runSet.plan, profile);
  const matrix = useDemoMatrix(profile, inPlan);
  const catalog = useMutationCatalog(profile);
  const titles = catalogTitles(catalog.data);
  const selectedRun = useSelectedRun();
  const run = useDemoRun(selectedRun);

  return (
    <>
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
          title={`The demonstration run set has no ${profileLabel(profile)} profile.`}
          description={`Its profiles: ${runSet.plan.profiles.map(profileLabel).join(", ")}. Switch the hash algorithm or the signature form.`}
        />
      )}
      {selectedRun === null ? null : (
        <RunDetailPanel
          runId={selectedRun}
          run={run}
          closeHref={hrefWith(location, { [RUN_PARAM]: null })}
          mutationTitles={titles}
        />
      )}
      <PageSection title="Export">
        <ExportButtons target={DEMO_EXPORTS} />
      </PageSection>
    </>
  );
}

/** The five workflow pages in order, one plain sentence each (DESIGN.md "Layout"). */
const LAB_STEPS = [
  {
    to: "/containers",
    label: "Containers",
    text: "Build a reference container from the sample files, or upload one.",
  },
  {
    to: "/mutations",
    label: "Mutations",
    text: "Apply a mutation: one controlled change to one metadata element.",
  },
  {
    to: "/runs",
    label: "Runs",
    text: "The runs execute each chosen verifier on the mutated container.",
  },
  {
    to: "/coverage",
    label: "Coverage",
    text: "Read the coverage matrix: which verifier detected which mutation.",
  },
  {
    to: "/diff",
    label: "Diff",
    text: "Open a metadata diff to see what the mutation changed and its hash impact.",
  },
] as const;

/** Where to start: the five steps of the lab, each linking to its page. */
function LabSteps() {
  const { algorithm } = useHashAlgorithm();
  const headingId = useId();
  const search = `?${HASH_PARAM}=${algorithm}`;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-sm">
      <h2 id={headingId} className="type-headline-md text-primary">
        How the lab works
      </h2>
      <ol className="grid gap-x-lg gap-y-md sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {LAB_STEPS.map((step, index) => (
          <li key={step.to} className="flex flex-col gap-xs">
            <span className="flex items-baseline gap-sm">
              <span aria-hidden="true" className="type-code-sm text-secondary">
                {index + 1}
              </span>
              <Link
                to={{ pathname: step.to, search }}
                className="type-label-md text-primary underline underline-offset-2"
              >
                {step.label}
              </Link>
            </span>
            <p className="type-body-sm text-secondary">{step.text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Public entry: the demonstration run set, readable without signing in (PRD F11). */
export function HomePage() {
  const { algorithm } = useHashAlgorithm();
  const demo = useDemoRunSet();
  const [signatureForm, setSignatureForm] = useSignatureForm(
    demo.data === undefined ? undefined : planForms(demo.data.run_set.plan),
  );

  let body;
  if (demo.isPending) body = <LoadingState label="Loading the demonstration run set." />;
  else if (demo.isError) {
    body = isApiError(demo.error, 404) ? (
      <EmptyState
        title="No demonstration runs yet."
        description="The coverage matrix of the demonstration run set appears here once it has been built from the bundled sample files."
      />
    ) : (
      <ErrorState
        step="Loading the demonstration run set"
        detail={describeApiError(demo.error)}
        retryLabel="Reload demonstration run set"
        onRetry={() => {
          void demo.refetch();
        }}
      />
    );
  } else body = <DemoMatrix demo={demo.data} />;

  return (
    <Page
      eyebrow="Demonstration data"
      title="Demonstration run set"
      description={`Which verifier detects which metadata mutation in an AFF4-L v1.0 Alpha container. Showing the ${HASH_ALGORITHM_LABELS[algorithm]} · ${SIGNATURE_FORM_LABELS[signatureForm]} profile.`}
      actions={
        demo.data === undefined ? undefined : (
          <ProfileControls signature={{ value: signatureForm, onValueChange: setSignatureForm }} />
        )
      }
    >
      <LabSteps />
      <DemoNotice />
      {body}
    </Page>
  );
}

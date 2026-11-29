import { useMemo, useState } from "react";
import { Link } from "react-router";
import { catalogTitles, useMutationSources, type MutationCreated } from "../api/mutations";
import { useMutationCatalog, useRunSets, useVerifiers } from "../api/run-sets";
import { needsSignIn } from "../api/runs";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { SessionGate } from "../components/account/SessionGate";
import { SignedOutState } from "../components/account/SignedOutState";
import { CreatedRuns } from "../components/mutations/CreatedRuns";
import { MutationForm } from "../components/mutations/MutationForm";
import { EvidenceNotice, Page } from "../components/page/Page";
import { ProfileControls } from "../components/page/ProfileControls";
import { errorText } from "../components/runs/run-format";
import { Button } from "../components/ui/Button";
import { EngravedDivider } from "../components/ui/EngravedDivider";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/states";

/** What a visitor reads here, and what a session that expired meanwhile shows. */
const VISITOR = {
  title: "Sign in to run mutations.",
  description:
    "A mutation makes one controlled change to one metadata element of a container, then runs the chosen verifiers on the changed container.",
  work: "Once signed in, you pick one of your containers, choose a mutation and the element it changes, and start one run per verifier.",
  next: "/mutations",
} as const;

function MutationsBody() {
  const { algorithm } = useHashAlgorithm();
  const containers = useMutationSources();
  const verifiers = useVerifiers();
  // Run sets are optional for a mutation; a signed-out visitor never reaches the form.
  const runSets = useRunSets({ limit: 200, offset: 0 }, containers.isSuccess);
  const catalog = useMutationCatalog({ hash_algorithm: algorithm, signature_form: "cms" });
  const titles = useMemo(() => catalogTitles(catalog.data), [catalog.data]);
  const [created, setCreated] = useState<MutationCreated | null>(null);

  let body;
  if (containers.isPending || verifiers.isPending) {
    body = <LoadingState label="Loading your containers and the verifiers" />;
  } else if (containers.isError && needsSignIn(containers.error)) {
    body = <SignedOutState {...VISITOR} />;
  } else if (containers.isError) {
    body = (
      <ErrorState
        step="Loading your containers"
        detail={errorText(containers.error)}
        retryLabel="Load containers again"
        onRetry={() => {
          void containers.refetch();
        }}
      />
    );
  } else if (verifiers.isError) {
    body = (
      <ErrorState
        step="Loading the verifiers"
        detail={errorText(verifiers.error)}
        retryLabel="Load verifiers again"
        onRetry={() => {
          void verifiers.refetch();
        }}
      />
    );
  } else if (containers.data.length === 0) {
    body = (
      <EmptyState
        title="No containers yet."
        description="A mutation starts from a container you built or uploaded. Add a container, then choose a mutation to apply to it."
        action={
          <Button asChild variant="secondary">
            <Link to="/containers">Add container</Link>
          </Button>
        }
      />
    );
  } else {
    body = (
      <>
        <MutationForm
          containers={containers.data}
          verifiers={verifiers.data.verifiers}
          runSets={runSets.data?.items ?? []}
          hashAlgorithm={algorithm}
          onCreated={setCreated}
        />
        {created === null ? null : (
          <>
            <EngravedDivider />
            <CreatedRuns
              key={created.mutation.id}
              created={created}
              mutationTitles={titles}
              runSets={runSets.data?.items ?? []}
            />
          </>
        )}
      </>
    );
  }

  return body;
}

/** Mutation lab (PRD F5): one controlled change to one element, run by the chosen verifiers. */
export function MutationsPage() {
  return (
    <Page
      title="Mutations"
      description="One controlled change to one element of a container. Each mutation is stored as a recipe so it can be replayed."
      actions={<ProfileControls />}
    >
      <EvidenceNotice />
      <SessionGate
        signInTitle={VISITOR.title}
        signInDescription={VISITOR.description}
        signInWork={VISITOR.work}
        next={VISITOR.next}
      >
        {() => <MutationsBody />}
      </SessionGate>
    </Page>
  );
}

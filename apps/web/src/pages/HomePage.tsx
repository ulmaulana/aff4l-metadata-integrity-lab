import { Link } from "react-router";
import { useHashAlgorithm } from "../app/hash-algorithm";
import { DemoNotice, Page } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/states";
import { HASH_ALGORITHM_LABELS } from "../lib/hash";

/** Public entry: the demonstration run set, readable without signing in (PRD F11). */
export function HomePage() {
  const { algorithm } = useHashAlgorithm();
  return (
    <Page
      eyebrow="Demonstration data"
      title="Demonstration run set"
      description={`Which verifier detects which metadata mutation in an AFF4-L v1.0 Alpha container. Showing ${HASH_ALGORITHM_LABELS[algorithm]} metadata hashes.`}
    >
      <DemoNotice />
      <EmptyState
        title="No demonstration runs yet."
        description="The coverage matrix of the demonstration run set appears here once it has been built from the bundled sample files."
        action={
          <Button asChild variant="secondary">
            <Link to="/method">Read the method</Link>
          </Button>
        }
      />
    </Page>
  );
}

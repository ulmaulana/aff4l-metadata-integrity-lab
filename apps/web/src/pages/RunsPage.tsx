import { Link } from "react-router";
import { Page } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/states";

export function RunsPage() {
  return (
    <Page
      title="Runs"
      description="One verifier executed once on one mutated container. Filter by result, verifier and mutation."
    >
      <EmptyState
        title="No runs yet."
        description="Run a mutation to see results here."
        action={
          <Button asChild variant="primary">
            <Link to="/mutations">Run mutation</Link>
          </Button>
        }
      />
    </Page>
  );
}

import { Link } from "react-router";
import { Page } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/states";

export function MutationsPage() {
  return (
    <Page
      title="Mutations"
      description="One controlled change to one element of a container. Each mutation is stored as a recipe so it can be replayed."
    >
      <EmptyState
        title="No mutations yet."
        description="Open a container and choose a mutation to apply. Its mutated container appears here."
        action={
          <Button asChild variant="secondary">
            <Link to="/containers">Open containers</Link>
          </Button>
        }
      />
    </Page>
  );
}

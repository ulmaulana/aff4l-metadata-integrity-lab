import { Link } from "react-router";
import { Page } from "../components/page/Page";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/states";

/** Metadata diff between a source and a mutated container (PRD F9). */
export function DiffPage() {
  return (
    <Page
      title="Metadata diff"
      description="Line diff of a metadata member between the source and the mutated container, with the hash impact as dot grids."
    >
      <EmptyState
        title="No mutation selected."
        description="Open a mutation to compare its metadata with the source container."
        action={
          <Button asChild variant="secondary">
            <Link to="/mutations">Open mutations</Link>
          </Button>
        }
      />
    </Page>
  );
}

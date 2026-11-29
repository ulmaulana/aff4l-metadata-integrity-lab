import { useId } from "react";
import { Link } from "react-router";
import type { MutationCreated, MutationId } from "../../api/mutations";
import type { RunSetOut } from "../../api/run-sets";
import { isActive, useRuns } from "../../api/runs";
import { formatDigest } from "../../lib/format";
import { LiveStatus } from "../runs/LiveStatus";
import { RunsTable } from "../runs/RunsTable";
import { Fact } from "../runs/fields";
import { Button } from "../ui/Button";

export interface CreatedRunsProps {
  created: MutationCreated;
  mutationTitles: Readonly<Partial<Record<MutationId, string>>>;
  /** The account's run sets, to name the one the runs were added to. */
  runSets: readonly Pick<RunSetOut, "id" | "name">[];
}

/**
 * What "Run mutation" made: the mutation with its recipe and changed members,
 * and its runs, updated while they are queued.
 */
export function CreatedRuns({ created, mutationTitles, runSets }: CreatedRunsProps) {
  const headingId = useId();
  const { mutation } = created;
  const live = useRuns({ mutationId: mutation.id });
  const runs = live.runs.length > 0 ? live.runs : created.runs;
  const active = runs.filter((run) => isActive(run.status));
  const processed = [
    ...new Set(active.flatMap((run) => (run.run_set_id === null ? [] : [run.run_set_id]))),
  ].map((id) => ({
    id,
    name: runSets.find((runSet) => runSet.id === id)?.name ?? `run set ${String(id)}`,
  }));
  const runsLink = `/runs?mutation_id=${String(mutation.id)}`;

  return (
    <section aria-labelledby={headingId} className="flex min-w-0 flex-col gap-md">
      <div className="flex flex-col gap-xs">
        <h2 id={headingId} className="type-headline-md text-primary">
          Mutation {String(mutation.id)}: {mutation.catalog_id} {mutation.title}
        </h2>
        <p className="type-body-md text-primary">
          {runs.length === 1 ? "1 run" : `${String(runs.length)} runs`} created from container{" "}
          <code className="type-code-sm">{String(mutation.source_container_id)}</code>. The mutated
          container is <code className="type-code-sm">{String(mutation.mutated_container_id)}</code>
          .
        </p>
      </div>
      <dl className="grid grid-cols-1 gap-md sm:grid-cols-2">
        <Fact label="Changed members" mono>
          {mutation.changed_members.length === 0 ? "None" : mutation.changed_members.join(", ")}
        </Fact>
        <Fact label="Recipe digest" mono>
          {formatDigest(mutation.recipe_digest)}
        </Fact>
      </dl>
      <LiveStatus
        activeRuns={active.length}
        outsideRunSets={active.filter((run) => run.run_set_id === null).length}
        runSets={processed}
      />
      {runs.length === 0 ? (
        <p className="type-body-sm text-secondary">
          No verifier was chosen, so no run was created.
        </p>
      ) : (
        <RunsTable runs={runs} mutationTitles={mutationTitles} caption="Created runs" />
      )}
      <div>
        <Button asChild variant="secondary">
          <Link to={runsLink}>Open runs</Link>
        </Button>
      </div>
    </section>
  );
}

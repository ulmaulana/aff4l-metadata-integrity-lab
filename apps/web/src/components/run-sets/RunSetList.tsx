import { useState } from "react";
import { Link } from "react-router";
import { useRunSets, type RunSetOut } from "../../api/run-sets";
import { formatTimestamp } from "../../lib/time";
import { Pager } from "../admin/Pager";
import { ErrorState, LoadingState } from "../ui/states";
import { profileLabel } from "./profile";
import { statusLine } from "./RunSetStatus";
import { describeApiError } from "../../api/client";

const PAGE_SIZE = 50;

function RunSetRow({ runSet, search }: { runSet: RunSetOut; search: string }) {
  return (
    <li className="flex flex-col gap-xs border-t border-b border-t-hairline-light border-b-hairline-dark py-md">
      <Link
        to={{ pathname: `/coverage/${String(runSet.id)}`, search }}
        className="self-start type-headline-md break-words text-primary underline-offset-2 hover:underline"
      >
        {runSet.name}
      </Link>
      <span className="type-body-sm text-secondary">
        {runSet.plan.profiles.map(profileLabel).join(", ")} · {runSet.plan.mutations.length}{" "}
        {runSet.plan.mutations.length === 1 ? "mutation" : "mutations"} ·{" "}
        {runSet.plan.verifiers.length}{" "}
        {runSet.plan.verifiers.length === 1 ? "verifier" : "verifiers"}
      </span>
      <span className="type-body-sm text-primary tabular-nums">
        {String(runSet.run_count)} {runSet.run_count === 1 ? "run" : "runs"}: {statusLine(runSet)}
      </span>
      <span className="type-code-sm text-secondary">
        Created {formatTimestamp(runSet.created_at)}
      </span>
    </li>
  );
}

/** The signed-in user's run sets, newest first, 50 per page. */
export function RunSetList({ search }: { search: string }) {
  const [offset, setOffset] = useState(0);
  const runSets = useRunSets({ limit: PAGE_SIZE, offset });

  if (runSets.isPending) return <LoadingState label="Loading your run sets." />;
  if (runSets.isError) {
    return (
      <ErrorState
        step="Loading your run sets"
        detail={describeApiError(runSets.error)}
        retryLabel="Reload run sets"
        onRetry={() => {
          void runSets.refetch();
        }}
      />
    );
  }
  if (runSets.data.total === 0) {
    return (
      <p className="py-md type-body-md text-secondary">
        No run sets yet. Create a run set below to see its coverage matrix here.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-md">
      <ul aria-label="Your run sets" className="flex flex-col">
        {runSets.data.items.map((runSet) => (
          <RunSetRow key={runSet.id} runSet={runSet} search={search} />
        ))}
      </ul>
      {runSets.data.total > PAGE_SIZE ? (
        <Pager
          noun="Run sets"
          total={runSets.data.total}
          offset={offset}
          limit={PAGE_SIZE}
          pending={runSets.isFetching}
          onOffsetChange={setOffset}
        />
      ) : null}
    </div>
  );
}

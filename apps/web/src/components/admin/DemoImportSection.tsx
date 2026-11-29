import { useDemoRunSet } from "../../api/run-sets";
import { ManifestImportPanel } from "../run-sets/ManifestImportPanel";
import { statusLine } from "../run-sets/RunSetStatus";
import { EmptyState, ErrorState, LoadingState } from "../ui/states";
import { describeApiError, isApiError } from "../../api/client";

/**
 * Manifest import into the public demonstration run set (PRD F6, F12): the
 * aff4-forensic column is filled by the CLI outside the service and imported
 * here by an admin.
 */
export function DemoImportSection() {
  const demo = useDemoRunSet();
  if (demo.isPending) return <LoadingState label="Loading the demonstration run set." />;
  if (demo.isError) {
    return isApiError(demo.error, 404) ? (
      <EmptyState
        title="The demonstration run set has not been prepared yet."
        description="Build it from the bundled sample files with the api's seed-demo command (python -m coverage_api.manage seed-demo); manifests can be imported once it exists."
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
  }
  const runSet = demo.data.run_set;
  return (
    <div className="flex flex-col gap-md">
      <p className="type-body-md text-primary">
        {runSet.name} (run set {runSet.id}): {statusLine(runSet)}.
      </p>
      <ManifestImportPanel
        runSetId={runSet.id}
        sources={runSet.plan.sources}
        sourceDownloadPath={(containerId) => `/api/demo/containers/${String(containerId)}/download`}
      />
    </div>
  );
}

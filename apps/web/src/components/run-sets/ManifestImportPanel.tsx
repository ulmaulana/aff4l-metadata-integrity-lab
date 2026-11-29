import { useState, type SubmitEvent } from "react";
import {
  MANIFEST_FILE_LIMIT,
  importProblems,
  readManifestsFile,
  saveImportPlan,
  useImportManifests,
  useImportPlan,
  type ImportOut,
  type PlanSourceOut,
} from "../../api/run-sets";
import { formatDigest, formatSize } from "../../lib/format";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { ErrorState, LoadingState } from "../ui/states";
import { SIGNATURE_FORM_LABELS, profileLabel } from "./profile";
import type { ImportPlanItemOut } from "../../api/run-sets";
import { describeApiError, openSignedDownload } from "../../api/client";

const column = dataTableColumnHelper<ImportPlanItemOut>();
const planColumns = column.columns([
  column.accessor("run_id", { header: "Run", meta: { align: "end" } }),
  column.accessor((item) => `${item.verifier} ${item.verifier_version}`, {
    id: "verifier",
    header: "Verifier",
  }),
  column.accessor(
    (item) => (typeof item.recipe.mutation === "string" ? item.recipe.mutation : ""),
    {
      id: "mutation",
      header: "Mutation",
    },
  ),
  column.accessor((item) => profileLabel(item.profile), { id: "profile", header: "Profile" }),
  column.accessor((item) => formatDigest(item.mutated_digest), {
    id: "mutated",
    header: "Mutated container digest",
    meta: { mono: true },
  }),
]);

type FileState =
  | { phase: "empty" }
  | { phase: "invalid"; message: string }
  | { phase: "ready"; name: string; manifests: Record<string, unknown>[] };

export interface ManifestImportPanelProps {
  runSetId: number;
  /** The run set's sources, which `execute-plan` needs on disk. */
  sources: readonly PlanSourceOut[];
  /** The API route that issues a download URL for one source container. */
  sourceDownloadPath: (containerId: number) => string;
}

/**
 * Imports run manifests made outside the service (PRD F6, ADR 0006): download
 * the import plan and the sources, run `coverage-lab execute-plan` on Linux,
 * then choose the manifests file it wrote. The API accepts a manifest only
 * when its recipe, source and mutated container digests match the run set's
 * own mutation; otherwise nothing is stored and every refusal is listed.
 */
export function ManifestImportPanel({
  runSetId,
  sources,
  sourceDownloadPath,
}: ManifestImportPanelProps) {
  const plan = useImportPlan(runSetId);
  const importer = useImportManifests(runSetId);
  const [file, setFile] = useState<FileState>({ phase: "empty" });
  const [submitted, setSubmitted] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [lastImport, setLastImport] = useState<ImportOut | null>(null);

  const choose = async (selected: File | null) => {
    setSubmitted(false);
    setLastImport(null);
    importer.reset();
    if (selected === null) {
      setFile({ phase: "empty" });
      return;
    }
    try {
      const manifests = await readManifestsFile(selected);
      setFile({ phase: "ready", name: selected.name, manifests });
    } catch (error) {
      setFile({
        phase: "invalid",
        message: error instanceof Error ? error.message : "The file could not be read.",
      });
    }
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitted(true);
    if (file.phase !== "ready") return;
    importer.mutate(file.manifests, {
      onSuccess: (out) => {
        setLastImport(out);
      },
    });
  };

  const fileError =
    file.phase === "invalid"
      ? file.message
      : submitted && file.phase === "empty"
        ? "Choose the manifests file."
        : undefined;
  const problems = importProblems(importer.error);
  const planData = plan.data;

  return (
    <div className="flex flex-col gap-md">
      {plan.isPending ? <LoadingState label="Loading the import plan." /> : null}
      {plan.isError ? (
        <ErrorState
          step="Loading the import plan"
          detail={describeApiError(plan.error)}
          retryLabel="Reload import plan"
          onRetry={() => {
            void plan.refetch();
          }}
        />
      ) : null}
      {planData === undefined ? null : planData.items.length === 0 ? (
        <p className="type-body-md text-secondary">
          No runs wait for an imported manifest in this run set.
        </p>
      ) : (
        <>
          <p className="type-body-md text-primary">
            {planData.items.length} {planData.items.length === 1 ? "run waits" : "runs wait"} for a
            manifest made outside the service.
          </p>
          <DataTable
            caption="Runs waiting for an imported manifest"
            columns={planColumns}
            data={planData.items}
            getRowId={(item) => String(item.run_id)}
          />
          <ol className="flex list-decimal flex-col gap-sm pl-lg type-body-md text-secondary">
            <li>
              <span className="flex flex-col items-start gap-sm">
                Download the import plan and the source containers.
                <span className="flex flex-wrap gap-sm">
                  <Button
                    onClick={() => {
                      saveImportPlan(planData);
                    }}
                  >
                    Download import plan
                  </Button>
                  {sources.map((source) => (
                    <Button
                      key={source.signature_form}
                      onClick={() => {
                        setDownloadError(null);
                        openSignedDownload(sourceDownloadPath(source.container_id)).catch(
                          (error: unknown) => {
                            setDownloadError(describeApiError(error));
                          },
                        );
                      }}
                    >
                      Download {SIGNATURE_FORM_LABELS[source.signature_form]} source
                    </Button>
                  ))}
                </span>
                {downloadError === null ? null : (
                  <span role="alert" className="type-body-md text-primary">
                    Downloading the source failed. {downloadError}
                  </span>
                )}
              </span>
            </li>
            <li>
              On Linux, put the sources in one folder and run{" "}
              <code className="type-code-sm break-words text-primary">
                coverage-lab execute-plan import-plan-run-set-{runSetId}.json sources --output
                manifests.json
              </code>
              .
            </li>
            <li>Choose the manifests file it wrote and import it.</li>
          </ol>
        </>
      )}

      <form noValidate onSubmit={onSubmit} className="flex flex-col items-start gap-sm">
        <InputField
          label="Manifests file"
          type="file"
          accept=".json,application/json"
          hint={`The JSON file execute-plan writes, at most ${formatSize(MANIFEST_FILE_LIMIT)} and 500 manifests.`}
          {...(fileError === undefined ? {} : { error: fileError })}
          disabled={importer.isPending}
          className="w-full max-w-96"
          onChange={(event) => {
            void choose(event.currentTarget.files?.[0] ?? null);
          }}
        />
        <Button type="submit" disabled={importer.isPending}>
          Import manifests
        </Button>
      </form>
      <div role="status" className="type-body-md text-primary">
        {file.phase === "ready" && !importer.isPending && lastImport === null
          ? `${file.name}: ${String(file.manifests.length)} ${file.manifests.length === 1 ? "manifest" : "manifests"} ready to import.`
          : null}
        {importer.isPending ? "Checking and importing the manifests." : null}
        {lastImport === null
          ? null
          : `Imported ${String(lastImport.imported.length)} ${lastImport.imported.length === 1 ? "run" : "runs"}. They are marked as imported everywhere they appear.`}
      </div>
      {importer.isError ? (
        <div role="alert" className="flex flex-col gap-xs">
          <p className="type-body-md text-primary">
            Importing the manifests failed. {describeApiError(importer.error)}
          </p>
          {problems.length === 0 ? null : (
            <ul className="flex flex-col gap-xs">
              {problems.map((problem) => (
                <li key={problem.index} className="type-body-sm text-primary">
                  Manifest {problem.index}: {problem.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}

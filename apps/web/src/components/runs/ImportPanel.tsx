import { useId, useState, type SubmitEvent } from "react";
import { downloadContainer } from "../../api/containers";
import {
  MANIFEST_FILE_LIMIT,
  importProblems,
  readManifestsFile,
  saveImportPlan,
  statusCount,
  useImportManifests,
  useImportPlan,
  type RunSetOut,
} from "../../api/run-sets";
import { formatDigest, formatSize } from "../../lib/format";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { SIGNATURE_FORM_LABELS } from "../run-sets/profile";
import { errorText } from "./run-format";

/** The command-line call that turns the plan into manifests (apps/cli `execute-plan`). */
export function executePlanCommand(planFile: string): string {
  return `uv run coverage-lab execute-plan ${planFile} sources --output manifests.json`;
}

const DEFAULT_PLAN_FILE = "plan.json";

type ImportState =
  | { phase: "idle" }
  | { phase: "reading" }
  | { phase: "sending"; count: number }
  | { phase: "done"; imported: number }
  | { phase: "failed"; message: string; problems: readonly { index: number; reason: string }[] };

function plural(count: number, one: string, many: string): string {
  return `${String(count)} ${count === 1 ? one : many}`;
}

/**
 * Import of manifests made outside the service (PRD F6, ADR 0006): download
 * the plan and the sources, run the command-line tool, upload manifests.json.
 * The file is read in the browser and sent as JSON, under the 4 MB limit.
 */
export function ImportPanel({ runSet }: { runSet: RunSetOut }) {
  const headingId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | undefined>(undefined);
  const [state, setState] = useState<ImportState>({ phase: "idle" });
  const [download, setDownload] = useState<string | null>(null);
  const [plan, setPlan] = useState<{ fileName: string; runs: number } | null>(null);
  const importing = useImportManifests(runSet.id);
  // Read only when the plan is downloaded; the coverage page shows it instead.
  const importPlan = useImportPlan(runSet.id, false);
  const waiting = statusCount(runSet, "awaiting_import");
  const working = state.phase === "reading" || state.phase === "sending";
  const planFile = plan?.fileName ?? DEFAULT_PLAN_FILE;

  const start = async (selected: File) => {
    setState({ phase: "reading" });
    let manifests: Record<string, unknown>[];
    try {
      manifests = await readManifestsFile(selected);
    } catch (error) {
      setState({ phase: "failed", message: errorText(error), problems: [] });
      return;
    }
    setState({ phase: "sending", count: manifests.length });
    try {
      const result = await importing.mutateAsync(manifests);
      // useImportManifests refreshes the runs list, the run set and the import plan.
      setState({ phase: "done", imported: result.imported.length });
    } catch (error) {
      setState({ phase: "failed", message: errorText(error), problems: importProblems(error) });
    }
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (file === null) {
      setFileError("Choose the manifests.json file.");
      return;
    }
    if (file.size > MANIFEST_FILE_LIMIT) return;
    void start(file);
  };

  return (
    <section
      aria-labelledby={headingId}
      className="flex min-w-0 flex-col gap-md border-l-2 border-l-primary bg-on-primary px-sm py-md sm:px-md"
    >
      <div className="flex flex-col gap-xs">
        <h2 id={headingId} className="type-headline-md text-primary">
          Import manifests for {runSet.name}
        </h2>
        <p className="max-w-[72ch] type-body-md text-primary">
          {plural(waiting, "run of this run set waits", "runs of this run set wait")} for a manifest
          made outside the service. The command-line tool replays each recipe, checks that the
          mutated container is byte-identical and runs the verifier; the service accepts a manifest
          only when its recipe, source and mutated container digests match.
        </p>
      </div>

      <ol className="flex min-w-0 list-decimal flex-col gap-md pl-md type-body-md text-primary sm:pl-lg">
        <li className="flex flex-col items-start gap-sm">
          <span>Download the import plan.</span>
          <Button
            variant="secondary"
            onClick={() => {
              setDownload(null);
              // The same import plan query the coverage page uses, read fresh for the file.
              void importPlan.refetch().then((result) => {
                if (result.data === undefined) {
                  setDownload(`Downloading the import plan failed: ${errorText(result.error)}`);
                  return;
                }
                setPlan({ fileName: saveImportPlan(result.data), runs: result.data.items.length });
              });
            }}
          >
            Download import plan
          </Button>
          {plan === null ? null : (
            <span className="type-body-sm text-secondary">
              <code className="type-code-sm">{plan.fileName}</code> lists{" "}
              {plural(plan.runs, "run", "runs")}.
            </span>
          )}
        </li>
        <li className="flex flex-col items-start gap-sm">
          <span>
            Download the run set&apos;s source containers into a folder named{" "}
            <code className="type-code-sm">sources</code>.
          </span>
          <ul className="flex max-w-full min-w-0 flex-col gap-sm">
            {runSet.plan.sources.map((source) => (
              <li key={source.container_id} className="flex min-w-0 flex-col items-start gap-xs">
                <Button
                  variant="secondary"
                  className="h-auto min-h-11 max-w-full py-sm text-left whitespace-normal"
                  onClick={() => {
                    setDownload(null);
                    downloadContainer(source.container_id).catch((error: unknown) => {
                      setDownload(`Downloading the source container failed: ${errorText(error)}`);
                    });
                  }}
                >
                  Download source ({SIGNATURE_FORM_LABELS[source.signature_form]})
                </Button>
                <code className="type-code-sm break-all text-secondary">
                  {formatDigest(source.digest)}
                </code>
              </li>
            ))}
          </ul>
        </li>
        <li className="flex min-w-0 flex-col gap-sm">
          <span>
            Run the command-line tool where the verifier is installed (Linux, for example CI):
          </span>
          <code className="block max-w-full overflow-x-auto bg-neutral px-sm py-sm type-code-md break-all whitespace-pre-wrap text-primary">
            {executePlanCommand(planFile)}
          </code>
        </li>
        <li className="flex min-w-0 flex-col gap-sm">
          <span>
            Upload <code className="type-code-sm">manifests.json</code>.
          </span>
          <form noValidate onSubmit={onSubmit} className="flex min-w-0 flex-col items-start gap-md">
            <InputField
              label="Manifests file"
              type="file"
              accept=".json,application/json"
              hint={`The file is read in this browser and sent as JSON, so it must stay under ${formatSize(MANIFEST_FILE_LIMIT)}.`}
              {...(fileError === undefined ? {} : { error: fileError })}
              disabled={working}
              className="w-full max-w-96"
              onChange={(event) => {
                const selected = event.currentTarget.files?.[0] ?? null;
                setFile(selected);
                setState({ phase: "idle" });
                setFileError(
                  selected !== null && selected.size > MANIFEST_FILE_LIMIT
                    ? `The file is ${formatSize(selected.size, "up")}; the limit is ${formatSize(MANIFEST_FILE_LIMIT)}.`
                    : undefined,
                );
              }}
            />
            <Button type="submit" variant="secondary" disabled={working}>
              Import manifests
            </Button>
          </form>
        </li>
      </ol>

      {download === null ? null : (
        <p role="alert" className="type-body-sm text-primary">
          {download}
        </p>
      )}

      <div role="status" className="type-body-md text-primary">
        {state.phase === "reading" ? "Reading manifests.json" : null}
        {state.phase === "sending"
          ? `Sending ${plural(state.count, "manifest", "manifests")}`
          : null}
        {state.phase === "done"
          ? `Imported ${plural(state.imported, "run", "runs")}. Imported runs are marked as imported.`
          : null}
      </div>

      {state.phase === "failed" ? (
        <div role="alert" className="flex min-w-0 flex-col gap-sm">
          <p className="type-headline-md text-primary">Importing the manifests failed.</p>
          <p className="type-body-md text-secondary">{state.message}</p>
          {state.problems.length === 0 ? null : (
            <>
              <ul aria-label="Refused manifests" className="flex min-w-0 flex-col gap-xs">
                {state.problems.map((problem) => (
                  <li key={problem.index} className="type-body-sm break-words text-primary">
                    <code className="type-code-sm">manifests[{String(problem.index)}]</code>:{" "}
                    {problem.reason}
                  </li>
                ))}
              </ul>
              <p className="type-body-sm text-secondary">
                Fix the refused manifests and choose Import manifests again.
              </p>
            </>
          )}
        </div>
      ) : null}
    </section>
  );
}

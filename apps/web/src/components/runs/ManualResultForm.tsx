import { useId, useState, type SubmitEvent } from "react";
import {
  EVIDENCE_LIMIT,
  ManualResultFailure,
  downloadMutatedContainer,
  evidenceProblem,
  useRecordManualResult,
  type ManualResultStep,
  type RunOut,
  type RunVerdict,
} from "../../api/runs";
import { cn } from "../../lib/cn";
import { formatSize } from "../../lib/format";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { ErrorState } from "../ui/states";
import { UploadProgress } from "../ui/UploadProgress";
import type { UploadProgress as UploadProgressValue } from "../../api/uploads";
import { TextAreaField } from "./fields";
import { errorText } from "./run-format";

const STEP_LABELS: Readonly<Record<ManualResultStep, string>> = {
  prepare: "Preparing the upload",
  send: "Sending the screenshot or log",
  record: "Recording the result",
};

const VERDICTS: readonly { value: RunVerdict; label: string; description: string }[] = [
  { value: "valid", label: "Valid", description: "The verifier reported the container as valid." },
  {
    value: "invalid",
    label: "Invalid",
    description: "The verifier reported the container or an element as invalid.",
  },
  {
    value: "error",
    label: "Error",
    description: "The verifier crashed or its report could not be read.",
  },
];

const TOOL_VERSION_MAX = 64;
const NOTE_MAX = 4000;

interface Problems {
  verdict?: string;
  toolVersion?: string;
  evidence?: string;
}

/**
 * The manual adapter's form (PRD F6): download the mutated container, run the
 * verifier by hand, then record its verdict, its version, a note and a
 * screenshot or log. The result is marked as manually recorded everywhere.
 */
export function ManualResultForm({
  run,
}: {
  run: Pick<RunOut, "id" | "mutation_id" | "verifier">;
}) {
  const headingId = useId();
  const verdictName = useId();
  const [verdict, setVerdict] = useState<RunVerdict | null>(null);
  const [toolVersion, setToolVersion] = useState("");
  const [note, setNote] = useState("");
  const [evidence, setEvidence] = useState<File | null>(null);
  const [problems, setProblems] = useState<Problems>({});
  const [step, setStep] = useState<ManualResultStep | null>(null);
  const [progress, setProgress] = useState<UploadProgressValue | null>(null);
  const [download, setDownload] = useState<
    { phase: "idle" | "working" } | { phase: "failed"; message: string }
  >({ phase: "idle" });
  const record = useRecordManualResult(run.id);

  const submit = () => {
    if (verdict === null) return;
    setStep(null);
    setProgress(null);
    record.mutate({
      input: { verdict, toolVersion, note, evidence },
      onStep: setStep,
      onProgress: setProgress,
    });
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found: Problems = {};
    if (verdict === null) found.verdict = "Choose the verdict the verifier showed.";
    if (toolVersion.trim() === "") found.toolVersion = "Enter the version the verifier showed.";
    if (evidence !== null) {
      const problem = evidenceProblem(evidence);
      if (problem !== null) found.evidence = problem;
    }
    setProblems(found);
    if (Object.keys(found).length === 0) submit();
  };

  const failedStep =
    record.error instanceof ManualResultFailure ? record.error.step : (step ?? "record");

  return (
    <section aria-labelledby={headingId} className="flex min-w-0 flex-col gap-md">
      <h3 id={headingId} className="type-headline-md text-primary">
        Record the manual result
      </h3>
      <ol className="flex max-w-[72ch] list-decimal flex-col gap-xs pl-lg type-body-md text-primary">
        <li>Download the mutated container.</li>
        <li>
          Open it in {run.verifier.display_name} {run.verifier.version} and run its verification.
        </li>
        <li>Record the verdict it showed, its version and a screenshot or log.</li>
      </ol>
      <div className="flex flex-col items-start gap-xs">
        <Button
          variant="secondary"
          disabled={download.phase === "working"}
          onClick={() => {
            setDownload({ phase: "working" });
            downloadMutatedContainer(run.mutation_id).then(
              () => {
                setDownload({ phase: "idle" });
              },
              (error: unknown) => {
                setDownload({ phase: "failed", message: errorText(error) });
              },
            );
          }}
        >
          Download mutated container
        </Button>
        {download.phase === "failed" ? (
          <p role="alert" className="type-body-sm text-primary">
            Downloading the mutated container failed: {download.message}
          </p>
        ) : null}
      </div>

      <form noValidate onSubmit={onSubmit} className="flex min-w-0 flex-col items-start gap-md">
        <fieldset
          aria-describedby={problems.verdict === undefined ? undefined : `${verdictName}-error`}
          aria-invalid={problems.verdict === undefined ? undefined : true}
          className="flex min-w-0 flex-col gap-xs"
        >
          <legend className="pb-xs type-label-md text-secondary">
            Verdict shown by the verifier
          </legend>
          <div className="flex flex-wrap">
            {VERDICTS.map((option) => (
              <label
                key={option.value}
                className={cn(
                  "inline-flex h-11 cursor-pointer items-center rounded-none px-md type-label-md",
                  "bg-on-primary text-primary transition-colors not-has-checked:hover:bg-hairline-light",
                  "has-checked:bg-primary has-checked:text-on-primary",
                  "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-primary",
                  "forced-colors:border forced-colors:border-[color:ButtonText]",
                  "forced-colors:has-checked:forced-color-adjust-none forced-colors:has-checked:border-[color:Highlight]",
                  "forced-colors:has-checked:bg-[color:Highlight] forced-colors:has-checked:text-[color:HighlightText]",
                )}
              >
                <input
                  type="radio"
                  name={verdictName}
                  value={option.value}
                  checked={verdict === option.value}
                  onChange={() => {
                    setVerdict(option.value);
                    setProblems((current) => ({ ...current, verdict: undefined }));
                  }}
                  className="sr-only"
                />
                {option.label}
              </label>
            ))}
          </div>
          {verdict === null ? null : (
            <p className="type-body-sm text-secondary">
              {VERDICTS.find((option) => option.value === verdict)?.description}
            </p>
          )}
          {problems.verdict === undefined ? null : (
            <p id={`${verdictName}-error`} className="type-body-sm text-primary">
              {problems.verdict}
            </p>
          )}
        </fieldset>

        <InputField
          label="Verifier version shown"
          value={toolVersion}
          maxLength={TOOL_VERSION_MAX}
          autoComplete="off"
          spellCheck={false}
          hint={`As the verifier reports it. This run expects ${run.verifier.display_name} ${run.verifier.version}.`}
          {...(problems.toolVersion === undefined ? {} : { error: problems.toolVersion })}
          className="w-full max-w-96"
          onChange={(event) => {
            setToolVersion(event.currentTarget.value);
          }}
        />

        <TextAreaField
          label="Note"
          value={note}
          maxLength={NOTE_MAX}
          hint={`Optional. What the verifier reported, in its own words. At most ${String(NOTE_MAX)} characters.`}
          className="w-full max-w-[72ch]"
          onChange={(event) => {
            setNote(event.currentTarget.value);
          }}
        />

        <InputField
          label="Screenshot or log"
          type="file"
          accept=".png,.jpg,.jpeg,.txt,.log,image/png,image/jpeg,text/plain"
          hint={`Optional. A PNG or JPEG screenshot or a plain text log, at most ${formatSize(EVIDENCE_LIMIT)}.`}
          {...(problems.evidence === undefined ? {} : { error: problems.evidence })}
          className="w-full max-w-96"
          onChange={(event) => {
            const selected = event.currentTarget.files?.[0] ?? null;
            setEvidence(selected);
            setProblems((current) => ({
              ...current,
              evidence: selected === null ? undefined : (evidenceProblem(selected) ?? undefined),
            }));
          }}
        />

        <Button type="submit" variant="secondary" disabled={record.isPending}>
          Record result
        </Button>
      </form>

      <div role="status" className="flex flex-col gap-xs type-body-md text-primary">
        {record.isPending && step !== null ? <p>{STEP_LABELS[step]}</p> : null}
        {record.isPending && step === "send" && progress !== null ? (
          <UploadProgress progress={progress} />
        ) : null}
        {record.isSuccess ? "Result recorded. It is marked as manually recorded." : null}
      </div>
      {record.isError ? (
        <ErrorState
          step={STEP_LABELS[failedStep]}
          detail={errorText(record.error)}
          retryLabel="Record result"
          onRetry={submit}
          className="py-md"
        />
      ) : null}
    </section>
  );
}

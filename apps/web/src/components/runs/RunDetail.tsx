import type { UseQueryResult } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { describeApiError, isApiError } from "../../api/client";
import {
  downloadAttachment,
  useRerun,
  useRunDetail,
  type CommandOut,
  type ManifestOut,
  type RunDetailOut,
  type RunOut,
} from "../../api/runs";
import type { MutationId } from "../../api/types";
import { formatDigest, formatDuration, formatSize } from "../../lib/format";
import { formatTimestamp } from "../../lib/time";
import { profileLabel } from "../run-sets/profile";
import { Button } from "../ui/Button";
import { CodeViewer } from "../ui/CodeViewer";
import { EngravedDivider } from "../ui/EngravedDivider";
import { StatusMark } from "../ui/StatusMark";
import { EmptyState, ErrorState, LoadingState } from "../ui/states";
import { Fact, FlagList } from "./fields";
import { ManualResultForm } from "./ManualResultForm";
import {
  RUN_STATUS_DESCRIPTIONS,
  errorText,
  runFlags,
  runStatusWord,
  sandboxWord,
  verifierLabel,
} from "./run-format";

type MutationTitles = Readonly<Partial<Record<MutationId, string>>>;

const SUPPORT_LABELS: Readonly<Record<NonNullable<ManifestOut["support"]>, string>> = {
  supported: "Supported",
  not_supported: "Not supported",
  unknown: "Unknown",
};

const VERDICT_LABELS: Readonly<Record<ManifestOut["verdict"], string>> = {
  valid: "Valid",
  invalid: "Invalid",
  error: "Error",
};

/** One command line as it was run, quoting arguments that contain spaces or quotes. */
export function formatArgv(argv: readonly string[]): string {
  return argv.map((arg) => (/[\s"]/.test(arg) ? JSON.stringify(arg) : arg)).join(" ");
}

function programName(argv: readonly string[]): string {
  const program = (argv[0] ?? "").split(/[\\/]/).at(-1) ?? "";
  return [program, argv[1]].filter((part) => part !== undefined && part !== "").join(" ");
}

/** The step that failed in a run that ended in Error, with its exit code. */
export function failedStep(manifest: ManifestOut): {
  step: string;
  exitCode: number | undefined;
  detail: string | undefined;
} {
  const failed = manifest.commands.find(
    (command) => command.timed_out || (command.exit_code !== null && command.exit_code !== 0),
  );
  if (failed !== undefined) {
    return {
      step: `Command ${programName(failed.argv)}`,
      exitCode: failed.exit_code ?? undefined,
      detail: failed.timed_out
        ? `The command timed out. ${manifest.error ?? ""}`.trim()
        : (manifest.error ?? undefined),
    };
  }
  return {
    step: `Run of ${manifest.verifier_name} ${manifest.verifier_version}`,
    exitCode: manifest.exit_code ?? undefined,
    detail: manifest.error ?? undefined,
  };
}

/**
 * The flags a run carries in its detail: the list flags plus whether its
 * manifest records a sandbox (nothing until it has one; ADR 0006).
 */
export function detailFlags(run: RunDetailOut): string[] {
  const sandbox = sandboxWord(run);
  return sandbox === null ? runFlags(run) : [...runFlags(run), sandbox];
}

function Timestamp({ iso }: { iso: string | null }) {
  if (iso === null) return <>Not recorded</>;
  return <time dateTime={iso}>{formatTimestamp(iso)}</time>;
}

function OutputBlock({
  title,
  output,
  truncated,
}: {
  title: string;
  output: string;
  truncated: boolean;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-xs">
      <CodeViewer title={title} code={output} />
      {truncated ? (
        <p className="type-body-sm text-primary">
          Output truncated at 64 KB. The manifest keeps the first 64 KB only.
        </p>
      ) : null}
    </div>
  );
}

function CommandItem({ command, index }: { command: CommandOut; index: number }) {
  const number = String(index + 1);
  return (
    <li className="flex min-w-0 flex-col gap-sm border-l-2 border-l-secondary pl-md">
      <p className="type-label-md text-primary">Command {number}</p>
      <code className="block max-w-full overflow-x-auto bg-on-primary px-sm py-xs type-code-sm break-all whitespace-pre-wrap text-primary">
        {formatArgv(command.argv)}
      </code>
      <dl className="grid grid-cols-2 gap-sm sm:grid-cols-4">
        <Fact label="Exit code" mono>
          {command.exit_code === null ? "None" : String(command.exit_code)}
        </Fact>
        <Fact label="Duration" mono>
          {formatDuration(command.duration_ms)}
        </Fact>
        <Fact label="Timed out">{command.timed_out ? "Yes" : "No"}</Fact>
        <Fact label="Sandboxed">{command.sandboxed ? "Yes" : "No, not sandboxed"}</Fact>
      </dl>
      <OutputBlock
        title={`Output of command ${number}`}
        output={command.output}
        truncated={command.output_truncated}
      />
    </li>
  );
}

function ManifestView({
  run,
  manifest,
  mutationTitles,
}: {
  run: RunDetailOut;
  manifest: ManifestOut;
  mutationTitles: MutationTitles;
}) {
  const title = mutationTitles[manifest.mutation];
  return (
    <div className="flex min-w-0 flex-col gap-md">
      <dl className="grid grid-cols-1 gap-md sm:grid-cols-2 lg:grid-cols-3">
        <Fact label="Specification revision">{manifest.spec_revision}</Fact>
        <Fact label="Mutation">
          {manifest.mutation}
          {title === undefined ? null : ` · ${title}`}
        </Fact>
        <Fact label="Profile">{profileLabel(manifest.profile)}</Fact>
        <Fact label="Verifier">
          {manifest.verifier_name} {manifest.verifier_version} ({manifest.mode})
        </Fact>
        <Fact label="Verdict reported by the verifier">{VERDICT_LABELS[manifest.verdict]}</Fact>
        <Fact label="Capability">
          {manifest.support === null ? "Not applicable" : SUPPORT_LABELS[manifest.support]}
          {manifest.capability_confirmed ? "" : ", capability unconfirmed"}
        </Fact>
        <Fact label="OpenSSL version" mono>
          {manifest.openssl_version ?? "Not used"}
        </Fact>
        {/* ADR 0006: verifiers run inside the api process, so runs record "not sandboxed". */}
        <Fact label="Sandboxed">{manifest.sandboxed ? "Yes" : "No, not sandboxed"}</Fact>
        <Fact label="Exit code" mono>
          {manifest.exit_code === null ? "None" : String(manifest.exit_code)}
        </Fact>
        <Fact label="Duration" mono>
          {formatDuration(manifest.duration_ms)}
        </Fact>
        <Fact label="Queued" mono>
          <Timestamp iso={run.queued_at} />
        </Fact>
        <Fact label="Started" mono>
          <Timestamp iso={manifest.started_at} />
        </Fact>
        <Fact label="Finished" mono>
          <Timestamp iso={manifest.finished_at} />
        </Fact>
        {manifest.error === null ? null : (
          <Fact label="Error" className="sm:col-span-2 lg:col-span-3">
            {manifest.error}
          </Fact>
        )}
        <Fact label="Source container digest" mono className="sm:col-span-2 lg:col-span-3">
          {formatDigest(manifest.source_digest)}
        </Fact>
        <Fact label="Mutated container digest" mono className="sm:col-span-2 lg:col-span-3">
          {formatDigest(manifest.container_digest)}
        </Fact>
        <Fact label="Recipe digest" mono className="sm:col-span-2 lg:col-span-3">
          {formatDigest(manifest.recipe_digest)}
        </Fact>
      </dl>
      <CodeViewer title="Recipe" code={JSON.stringify(manifest.recipe, null, 2)} />
      {manifest.commands.length === 0 ? (
        <p className="type-body-sm text-secondary">No command ran for this run.</p>
      ) : (
        <ol aria-label="Commands" className="flex min-w-0 flex-col gap-md">
          {manifest.commands.map((command, index) => (
            <CommandItem key={index} command={command} index={index} />
          ))}
        </ol>
      )}
      <OutputBlock
        title="Captured output"
        output={manifest.output}
        truncated={manifest.output_truncated}
      />
    </div>
  );
}

function ResultLine({ run }: { run: RunDetailOut }) {
  return (
    <div className="flex flex-wrap items-center gap-md">
      {run.baseline_verdict !== null ? (
        <StatusMark baseline={run.baseline_verdict} />
      ) : run.result !== null ? (
        <StatusMark result={run.result} />
      ) : (
        <span className="type-label-md text-primary">{runStatusWord(run)}</span>
      )}
      {run.catalog_id === "M12" ? (
        <span className="type-label-sm text-secondary">
          Baseline verdict, not counted in coverage
        </span>
      ) : null}
      <FlagList flags={detailFlags(run)} />
    </div>
  );
}

function Attachment({
  run,
  download,
}: {
  run: RunDetailOut;
  download: ((runId: number) => Promise<void>) | undefined;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  if (run.attachment === null) return null;
  const { attachment } = run;
  return (
    <div className="flex min-w-0 flex-col gap-sm">
      <p className="type-label-md text-primary">Screenshot or log</p>
      <dl className="grid grid-cols-1 gap-sm sm:grid-cols-3">
        <Fact label="Type" mono>
          {attachment.content_type}
        </Fact>
        <Fact label="Size" mono>
          {formatSize(attachment.size)}
        </Fact>
        <Fact label="Recorded" mono>
          <Timestamp iso={attachment.created_at} />
        </Fact>
        <Fact label="SHA-256" mono className="sm:col-span-3">
          {formatDigest(attachment.sha256)}
        </Fact>
      </dl>
      {download === undefined ? null : (
        <div>
          <Button
            variant="secondary"
            onClick={() => {
              setProblem(null);
              download(run.id).catch((error: unknown) => {
                setProblem(errorText(error));
              });
            }}
          >
            Download screenshot or log
          </Button>
        </div>
      )}
      {problem === null ? null : (
        <p role="alert" className="type-body-sm text-primary">
          Downloading the screenshot or log failed: {problem}
        </p>
      )}
    </div>
  );
}

/** What the owner of a run can do with it; absent on read-only views (demo, share links). */
export interface OwnerTools {
  rerun: () => void;
  rerunning: boolean;
  /** Shows the import section of the run's run set (for a run awaiting import). */
  onOpenImport?: ((runSetId: number) => void) | undefined;
}

export interface RunDetailViewProps {
  run: RunDetailOut;
  mutationTitles?: MutationTitles;
  owner?: OwnerTools;
  /** Downloads the run's screenshot or log; without it the attachment is described only. */
  downloadAttachment?: ((runId: number) => Promise<void>) | undefined;
}

/**
 * Everything a run recorded (PRD F7): its result or baseline verdict with its
 * flags, its manifest and evidence; with owner tools also the manual result
 * form, the import link and "Re-run".
 */
export function RunDetailView({
  run,
  mutationTitles = {},
  owner,
  downloadAttachment,
}: RunDetailViewProps) {
  const manifest = run.manifest;
  const title = mutationTitles[run.catalog_id];
  const failed =
    run.status === "finished" &&
    manifest !== null &&
    (run.result === "error" || run.baseline_verdict === "error");

  return (
    <div className="flex min-w-0 flex-col gap-md">
      <div className="flex flex-col gap-xs">
        <p className="type-label-sm text-secondary">
          Run {String(run.id)} · {run.catalog_id}
          {title === undefined ? "" : ` · ${title}`} · {verifierLabel(run.verifier)} ·{" "}
          {profileLabel(run.profile)}
          {run.rerun_of_id === null ? "" : ` · re-run of run ${String(run.rerun_of_id)}`}
        </p>
        <ResultLine run={run} />
      </div>

      {run.status === "finished" ? null : (
        <p className="max-w-[72ch] type-body-md text-primary">
          {RUN_STATUS_DESCRIPTIONS[run.status]}
        </p>
      )}

      {owner !== undefined && run.status === "awaiting_manual" ? (
        <ManualResultForm run={run} />
      ) : null}

      {owner?.onOpenImport !== undefined &&
      run.status === "awaiting_import" &&
      run.run_set_id !== null ? (
        <div>
          <Button
            variant="secondary"
            onClick={() => {
              if (run.run_set_id !== null) owner.onOpenImport?.(run.run_set_id);
            }}
          >
            Open import
          </Button>
        </div>
      ) : null}

      {owner !== undefined && failed ? (
        <ErrorState {...failedStep(manifest)} onRetry={owner.rerun} className="py-md" />
      ) : null}

      {manifest === null ? (
        <p className="type-body-sm text-secondary">
          No manifest yet. It is stored when the run finishes.
        </p>
      ) : (
        <ManifestView run={run} manifest={manifest} mutationTitles={mutationTitles} />
      )}
      <Attachment run={run} download={downloadAttachment} />

      {owner !== undefined && run.status === "finished" && !failed ? (
        <div>
          <Button variant="secondary" disabled={owner.rerunning} onClick={owner.rerun}>
            Re-run
          </Button>
        </div>
      ) : null}
    </div>
  );
}

export interface RunDetailProps {
  run: RunOut;
  /** Shows the import section of the run's run set (for a run awaiting import). */
  onOpenImport?: (runSetId: number) => void;
}

/** The detail of one of the owner's runs, loaded on demand (runs list, PRD F7). */
export function RunDetail({ run, onOpenImport }: RunDetailProps) {
  const detail = useRunDetail(run.id);
  const rerun = useRerun();

  if (detail.isPending) return <LoadingState label={`Loading run ${String(run.id)}`} />;
  if (detail.isError) {
    return (
      <ErrorState
        step={`Loading run ${String(run.id)}`}
        detail={errorText(detail.error)}
        retryLabel="Load run again"
        onRetry={() => {
          void detail.refetch();
        }}
      />
    );
  }

  const data = detail.data;
  return (
    <div className="flex min-w-0 flex-col gap-md">
      <RunDetailView
        run={data}
        downloadAttachment={downloadAttachment}
        owner={{
          rerun: () => {
            rerun.mutate(data.id);
          },
          rerunning: rerun.isPending,
          onOpenImport,
        }}
      />
      <div role="status" className="type-body-sm text-primary">
        {rerun.isPending ? "Starting the re-run" : null}
        {rerun.isSuccess
          ? `Re-run started: run ${String(rerun.data.id)} is ${runStatusWord(rerun.data).toLowerCase()}.`
          : null}
      </div>
      {rerun.isError ? (
        <p role="alert" className="type-body-sm text-primary">
          {errorText(rerun.error)}
        </p>
      ) : null}
    </div>
  );
}

export interface RunDetailPanelProps {
  runId: number;
  run: UseQueryResult<RunDetailOut>;
  /** Link that closes the panel (the page without `?run=`). */
  closeHref: string;
  mutationTitles: MutationTitles;
  /** Actions for this run, for example "Re-run" on a shared run set. */
  actions?: ReactNode;
  /** Downloads the run's screenshot or log, for example through a share link. */
  downloadAttachment?: ((runId: number) => Promise<void>) | undefined;
}

/**
 * One run opened from a matrix cell, below the matrix (demonstration and
 * shared run sets). It pushes the content below it down and takes focus when
 * another run is opened. Read-only: the actions come from the page.
 */
export function RunDetailPanel({
  runId,
  run,
  closeHref,
  mutationTitles,
  actions,
  downloadAttachment,
}: RunDetailPanelProps) {
  const headingId = useId();
  const sectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    sectionRef.current?.focus();
  }, [runId]);

  let body: ReactNode;
  if (run.isPending) body = <LoadingState label={`Loading run ${String(runId)}.`} />;
  else if (run.isError) {
    body = isApiError(run.error, 404) ? (
      <EmptyState
        title="No run with this id in this run set."
        description="Open a cell of the matrix to see its run."
      />
    ) : (
      <ErrorState
        step={`Loading run ${String(runId)}`}
        detail={describeApiError(run.error)}
        retryLabel="Reload run"
        onRetry={() => {
          void run.refetch();
        }}
      />
    );
  } else {
    body = (
      <RunDetailView
        run={run.data}
        mutationTitles={mutationTitles}
        downloadAttachment={downloadAttachment}
      />
    );
  }

  return (
    <section
      ref={sectionRef}
      tabIndex={-1}
      aria-labelledby={headingId}
      className="flex flex-col gap-md"
    >
      <div className="flex flex-wrap items-center justify-between gap-md">
        <h2 id={headingId} className="type-headline-md text-primary">
          Run {runId}
        </h2>
        <Link
          to={closeHref}
          className="inline-flex min-h-11 items-center type-label-md text-primary underline underline-offset-2"
        >
          Close run
        </Link>
      </div>
      {body}
      {actions}
      <EngravedDivider />
    </section>
  );
}

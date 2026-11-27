import { useEffect, useId, useRef, useState, type SubmitEvent } from "react";
import { Link } from "react-router";
import {
  CONTAINER_UPLOAD_LIMIT,
  UploadFailure,
  uploadContainer,
  type UploadProgress,
  type UploadStep,
  type UploadedContainer,
} from "../../api/uploads";
import { formatDigest, formatPercent, formatSize } from "../../lib/format";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { ErrorState } from "../ui/states";

const STEP_LABELS: Readonly<Record<UploadStep, string>> = {
  prepare: "Preparing the upload",
  send: "Sending the container",
  check: "Checking the container",
};

type UploadState =
  | { phase: "idle" }
  | { phase: "working"; step: UploadStep; progress: UploadProgress | null }
  | { phase: "done"; container: UploadedContainer }
  | { phase: "failed"; step: UploadStep; message: string };

export interface ContainerUploadFormProps {
  /** Injected in tests; the signed-URL upload of api/uploads.ts by default. */
  upload?: typeof uploadContainer;
}

/**
 * Adds a container (PRD F3): checks the 25 MB limit in the browser, sends the
 * file to the signed upload URL with visible progress, then shows what the api
 * recorded or why it rejected the container.
 */
export function ContainerUploadForm({ upload = uploadContainer }: ContainerUploadFormProps) {
  const headingId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | undefined>(undefined);
  const [state, setState] = useState<UploadState>({ phase: "idle" });
  const abort = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      abort.current?.abort();
    },
    [],
  );

  const start = async (selected: File) => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setState({ phase: "working", step: "prepare", progress: null });
    try {
      const container = await upload(selected, {
        signal: controller.signal,
        onStep: (step) => {
          setState({ phase: "working", step, progress: null });
        },
        onProgress: (progress) => {
          setState({ phase: "working", step: "send", progress });
        },
      });
      setState({ phase: "done", container });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      setState(
        error instanceof UploadFailure
          ? { phase: "failed", step: error.step, message: error.message }
          : { phase: "failed", step: "check", message: "The upload stopped unexpectedly." },
      );
    }
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (file === null) {
      setFileError("Choose a container file.");
      return;
    }
    if (file.size > CONTAINER_UPLOAD_LIMIT) return;
    void start(file);
  };

  const working = state.phase === "working";

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-md">
      <h2 id={headingId} className="type-headline-md text-primary">
        Add container
      </h2>
      <form noValidate onSubmit={onSubmit} className="flex flex-col items-start gap-md">
        <InputField
          label="Container file"
          type="file"
          accept=".aff4,.aff4l,.zip"
          hint={`An AFF4-L container (.aff4, .aff4l or .zip), at most ${formatSize(CONTAINER_UPLOAD_LIMIT)}.`}
          {...(fileError === undefined ? {} : { error: fileError })}
          disabled={working}
          className="w-full max-w-96"
          onChange={(event) => {
            const selected = event.currentTarget.files?.[0] ?? null;
            setFile(selected);
            setState({ phase: "idle" });
            setFileError(
              selected !== null && selected.size > CONTAINER_UPLOAD_LIMIT
                ? `The file is ${formatSize(selected.size, "up")}; the limit is ${formatSize(CONTAINER_UPLOAD_LIMIT)}.`
                : undefined,
            );
          }}
        />
        <Button type="submit" variant="primary" disabled={working}>
          Add container
        </Button>
      </form>

      <div role="status" className="flex flex-col gap-xs">
        {state.phase === "working" ? (
          <>
            <p className="type-body-md text-primary">{STEP_LABELS[state.step]}</p>
            {state.step === "send" && state.progress !== null ? (
              <>
                <progress
                  aria-label="Upload progress"
                  value={state.progress.sent}
                  max={state.progress.total}
                  className={[
                    "h-2 w-full max-w-96 appearance-none rounded-none bg-on-primary",
                    "[&::-webkit-progress-bar]:bg-on-primary [&::-webkit-progress-value]:bg-primary",
                    "[&::-moz-progress-bar]:bg-primary",
                  ].join(" ")}
                />
                <p className="type-label-sm text-secondary tabular-nums">
                  {formatSize(state.progress.sent)} of {formatSize(state.progress.total)} sent (
                  {formatPercent(state.progress.sent, state.progress.total)})
                </p>
              </>
            ) : null}
          </>
        ) : null}
        {state.phase === "done" ? (
          <p className="type-body-md text-primary">
            Added{" "}
            <Link
              to={`/containers/${String(state.container.id)}`}
              className="underline underline-offset-2"
            >
              {state.container.displayName}
            </Link>{" "}
            ({formatSize(state.container.size)}), digest{" "}
            <code className="type-code-sm break-words">{formatDigest(state.container.digest)}</code>
          </p>
        ) : null}
      </div>

      {state.phase === "failed" ? (
        <ErrorState
          step={STEP_LABELS[state.step]}
          detail={state.message}
          retryLabel="Re-run upload"
          onRetry={() => {
            if (file !== null) void start(file);
          }}
        />
      ) : null}
    </section>
  );
}

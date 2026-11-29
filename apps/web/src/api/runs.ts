/**
 * Runs (PRD F7) and manual results with their evidence (F6).
 *
 * Every shape comes from the API's OpenAPI schema through @coverage/api-types.
 * Query keys come from query-keys.ts. Run sets, their queue processing, the
 * import plan and manifest imports live in run-sets.ts; downloads and requests
 * go through client.ts; the evidence upload is the signed-URL flow of uploads.ts.
 */

import type { components } from "@coverage/api-types";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
  type QueryClient,
} from "@tanstack/react-query";
import { formatSize } from "../lib/format";
import {
  ApiError,
  MissingCsrfTokenError,
  NetworkError,
  apiFetch,
  describeApiError,
  getJson,
  isApiError,
  openSignedDownload,
  sendJson,
} from "./client";
import { downloadContainer } from "./containers";
import { batchMoved, useProcessingLoop, type ProcessingState } from "./processing";
import { queryKeys, withQuery } from "./query-keys";
import {
  EVIDENCE_UPLOAD_LIMIT,
  UploadFailure,
  uploadThroughSignedUrl,
  type UploadProgress,
  type UploadStep,
} from "./uploads";

type Schemas = components["schemas"];

export type RunOut = Schemas["RunOut"];
export type RunDetailOut = Schemas["RunDetailOut"];
export type RunPage = Schemas["RunPage"];
export type RunsProcessOut = Schemas["RunsProcessOut"];
export type ManifestOut = Schemas["ManifestOut"];
export type CommandOut = Schemas["CommandOut"];
export type RunStatus = Schemas["RunStatus"];
export type RunResult = Schemas["Result"];
export type RunVerdict = Schemas["Verdict"];
export type MutationId = Schemas["MutationId"];
export type MutationOut = Schemas["MutationOut"];
export type ManualResultIn = Schemas["ManualResultIn"];
export type EvidenceUploadStart = Schemas["EvidenceUploadStart"];
export type EvidenceContentType = EvidenceUploadStart["content_type"];

/** Run statuses that the queue still has to process (pending waits for a quota slot). */
export const ACTIVE_RUN_STATUSES = [
  "pending",
  "queued",
  "running",
] as const satisfies readonly RunStatus[];

/** Runs per page of the runs list. */
export const RUNS_PAGE_SIZE = 50;
/** How often a list looks again while runs are queued (modest, ADR 0006). */
export const LIVE_INTERVAL_MS = 5_000;
/** Screenshot or log of a manual run: at most 5 MiB (apps/api routes/common.py). */
export const EVIDENCE_LIMIT = EVIDENCE_UPLOAD_LIMIT;

export function isActive(status: RunStatus): boolean {
  return (ACTIVE_RUN_STATUSES as readonly RunStatus[]).includes(status);
}

/** The api answered that this needs a signed-in account. */
export function needsSignIn(error: unknown): boolean {
  return isApiError(error, 401);
}

// --- runs ---------------------------------------------------------------------------------

/** Filters of GET /api/runs (and of the shared run list); every value is optional. */
export interface RunFilters {
  result?: RunResult | undefined;
  /** The verdict of baseline runs (M12), which record a verdict instead of a result. */
  baselineVerdict?: RunVerdict | undefined;
  verifier?: string | undefined;
  mutation?: MutationId | undefined;
  runSetId?: number | undefined;
  mutationId?: number | undefined;
}

/** The query parameters of GET /api/runs for these filters (unset ones are left out). */
export function runParams(filters: RunFilters) {
  return {
    result: filters.result,
    baseline_verdict: filters.baselineVerdict,
    verifier: filters.verifier,
    mutation: filters.mutation,
    run_set_id: filters.runSetId,
    mutation_id: filters.mutationId,
  };
}

/** The path of one page of GET /api/runs with these filters. */
export function runsPath(filters: RunFilters, limit: number, offset: number): string {
  return withQuery("/api/runs", { ...runParams(filters), limit, offset });
}

export function fetchRuns(
  filters: RunFilters,
  limit: number,
  offset: number,
  signal?: AbortSignal,
): Promise<RunPage> {
  return getJson<RunPage>(runsPath(filters, limit, offset), signal);
}

export function fetchRun(runId: number, signal?: AbortSignal): Promise<RunDetailOut> {
  return getJson<RunDetailOut>(`/api/runs/${String(runId)}`, signal);
}

export function rerunRun(runId: number): Promise<RunOut> {
  return sendJson<RunOut>("POST", `/api/runs/${String(runId)}/rerun`);
}

/** The runs of every loaded page, each once, in list order. */
export function loadedRuns(data: InfiniteData<RunPage> | undefined): RunOut[] {
  const seen = new Set<number>();
  const runs: RunOut[] = [];
  for (const page of data?.pages ?? []) {
    for (const run of page.items) {
      // Pages are offsets into a list that grows at the top; skip a run seen twice.
      if (seen.has(run.id)) continue;
      seen.add(run.id);
      runs.push(run);
    }
  }
  return runs;
}

/** The offset of the next page of a run list, or undefined when every run is loaded. */
export function nextRunsOffset(last: RunPage, pages: readonly RunPage[]): number | undefined {
  const loaded = pages.reduce((count, page) => count + page.items.length, 0);
  return loaded < last.total ? loaded : undefined;
}

/** The account's runs, newest first, in pages; polls while any loaded run is queued. */
export function useRuns(filters: RunFilters) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.runs.list(runParams(filters)),
    queryFn: ({ pageParam, signal }) => fetchRuns(filters, RUNS_PAGE_SIZE, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: nextRunsOffset,
    refetchInterval: (current) =>
      loadedRuns(current.state.data).some((run) => isActive(run.status)) ? LIVE_INTERVAL_MS : false,
  });
  const total = query.data?.pages.at(-1)?.total ?? 0;
  return { ...query, runs: loadedRuns(query.data), total };
}

/** One run with its manifest; polls while it is queued or running. */
export function useRunDetail(runId: number) {
  return useQuery({
    queryKey: queryKeys.runs.detail(runId),
    queryFn: ({ signal }) => fetchRun(runId, signal),
    refetchInterval: (current) =>
      current.state.data !== undefined && isActive(current.state.data.status)
        ? LIVE_INTERVAL_MS
        : false,
  });
}

// --- processing standalone runs while the page is open (ADR 0006) ------------------------

/**
 * While the page shows queued runs of standalone mutations (runs outside any
 * run set), calls `POST /api/runs/process`, one short batch of the caller's
 * standalone queue, the way a run set page processes its own queue. When a
 * batch moved runs, the run lists, run details and the account's usage are
 * refreshed; the lists then tell the page whether runs still wait. A busy
 * answer (202, another batch of this queue runs) is not a failure.
 */
export function useRunsProcessing(active: boolean): ProcessingState {
  const client = useQueryClient();
  return useProcessingLoop("standalone-runs", active, async (signal) => {
    const out = await sendJson<RunsProcessOut>("POST", "/api/runs/process", undefined, signal);
    const moved = !out.busy && batchMoved(out.batch);
    if (moved && !signal.aborted) {
      void client.invalidateQueries({ queryKey: queryKeys.runs.all });
      // Finished runs free queue slots shown on the account page.
      void client.invalidateQueries({ queryKey: queryKeys.account.all });
    }
    return { busy: out.busy, batch: out.batch, moved, more: true };
  });
}

/** After a run changed: run lists, details, run set counts and matrices are stale. */
export async function invalidateRuns(client: QueryClient): Promise<void> {
  await Promise.all([
    client.invalidateQueries({ queryKey: queryKeys.runs.all }),
    client.invalidateQueries({ queryKey: queryKeys.runSets.all }),
  ]);
}

export function useRerun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: rerunRun,
    onSuccess: async () => {
      await Promise.all([
        invalidateRuns(client),
        // A run counts against the quota shown on the account page.
        client.invalidateQueries({ queryKey: queryKeys.account.all }),
      ]);
    },
  });
}

// --- downloads ----------------------------------------------------------------------------

/** Downloads the mutated container of a run, for a verifier that is run by hand (PRD F6). */
export async function downloadMutatedContainer(mutationId: number): Promise<void> {
  const mutation = await getJson<MutationOut>(`/api/mutations/${String(mutationId)}`);
  await downloadContainer(mutation.mutated_container_id);
}

/** Downloads the screenshot or log recorded with one of the owner's manual runs. */
export async function downloadAttachment(runId: number): Promise<void> {
  await openSignedDownload(`/api/runs/${String(runId)}/attachment`);
}

// --- manual results (F6) ------------------------------------------------------------------

/** The three steps of recording a manual result, named the way an error names them. */
export type ManualResultStep = "prepare" | "send" | "record";

/** The upload's steps in this flow's words: its last step records the result. */
const MANUAL_STEP: Readonly<Record<UploadStep, ManualResultStep>> = {
  prepare: "prepare",
  send: "send",
  check: "record",
};

export class ManualResultFailure extends Error {
  override readonly name = "ManualResultFailure";
  readonly step: ManualResultStep;

  constructor(step: ManualResultStep, message: string, options?: { cause: unknown }) {
    super(message, options);
    this.step = step;
  }
}

const EVIDENCE_TYPES: readonly EvidenceContentType[] = ["image/png", "image/jpeg", "text/plain"];

const EVIDENCE_EXTENSIONS: Readonly<Record<string, EvidenceContentType>> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  txt: "text/plain",
  log: "text/plain",
};

export const UNSUPPORTED_EVIDENCE = "Attach a PNG or JPEG screenshot or a plain text log.";

/** The evidence type the api accepts for this file, or null. The api checks the content again. */
export function evidenceContentType(file: Pick<File, "name" | "type">): EvidenceContentType | null {
  const declared = EVIDENCE_TYPES.find((type) => type === file.type);
  if (declared !== undefined) return declared;
  if (file.type !== "") return null;
  const extension = file.name.toLowerCase().split(".").at(-1) ?? "";
  return EVIDENCE_EXTENSIONS[extension] ?? null;
}

/** Why the api would refuse this evidence file, or null when it may be sent. */
export function evidenceProblem(file: File): string | null {
  if (file.size === 0) return "The file is empty.";
  if (file.size > EVIDENCE_LIMIT) {
    return `The file is ${formatSize(file.size, "up")}; the limit is ${formatSize(EVIDENCE_LIMIT)}.`;
  }
  return evidenceContentType(file) === null ? UNSUPPORTED_EVIDENCE : null;
}

export interface ManualResultInput {
  verdict: RunVerdict;
  /** The version the verifier showed, at most 64 characters. */
  toolVersion: string;
  note: string;
  evidence: File | null;
}

export interface ManualResultOptions {
  onStep?: (step: ManualResultStep) => void;
  onProgress?: (progress: UploadProgress) => void;
  signal?: AbortSignal;
}

function failure(step: ManualResultStep, error: unknown): unknown {
  if (error instanceof DOMException && error.name === "AbortError") return error;
  if (error instanceof ManualResultFailure) return error;
  const cause = error instanceof UploadFailure ? error.cause : error;
  if (cause instanceof MissingCsrfTokenError) {
    return new ManualResultFailure(step, "Sign in to record results.", { cause: error });
  }
  if (error instanceof UploadFailure) {
    return new ManualResultFailure(MANUAL_STEP[error.step], error.message, { cause: error });
  }
  if (error instanceof ApiError || error instanceof NetworkError) {
    return new ManualResultFailure(step, describeApiError(error), { cause: error });
  }
  if (error instanceof Error) return new ManualResultFailure(step, error.message, { cause: error });
  return new ManualResultFailure(step, String(error));
}

/**
 * Records what the owner saw in a manual verifier (PRD F6). With evidence it is the signed-URL
 * upload of uploads.ts with visible progress, whose last step records the
 * result with `evidence_upload_id`. Throws ManualResultFailure naming the step
 * that failed; aborts are rethrown.
 */
export async function recordManualResult(
  runId: number,
  input: ManualResultInput,
  options: ManualResultOptions = {},
): Promise<RunDetailOut> {
  const { onStep, onProgress, signal } = options;
  const base = `/api/runs/${String(runId)}`;
  const record = async (evidenceUploadId: number | null, recordSignal?: AbortSignal) => {
    const body: ManualResultIn = {
      verdict: input.verdict,
      tool_version: input.toolVersion.trim(),
      note: input.note,
      evidence_upload_id: evidenceUploadId,
    };
    return (await apiFetch(`${base}/manual-result`, {
      method: "POST",
      json: body,
      ...(recordSignal === undefined ? {} : { signal: recordSignal }),
    })) as RunDetailOut;
  };

  if (input.evidence === null) {
    onStep?.("record");
    try {
      return await record(null, signal);
    } catch (error) {
      throw failure("record", error);
    }
  }

  const file = input.evidence;
  const contentType = evidenceContentType(file);
  const problem = evidenceProblem(file);
  if (problem !== null || contentType === null) {
    throw new ManualResultFailure("prepare", problem ?? UNSUPPORTED_EVIDENCE);
  }
  const start: EvidenceUploadStart = {
    file_name: file.name,
    size: file.size,
    content_type: contentType,
  };
  try {
    return (await uploadThroughSignedUrl({
      startPath: `${base}/evidence-uploads`,
      startBody: start,
      file,
      limitBytes: EVIDENCE_LIMIT,
      onStep: (step) => onStep?.(MANUAL_STEP[step]),
      ...(onProgress === undefined ? {} : { onProgress }),
      ...(signal === undefined ? {} : { signal }),
      complete: (uploadId, completeSignal) => {
        const evidenceUploadId = Number(uploadId);
        if (!Number.isSafeInteger(evidenceUploadId)) {
          throw new ManualResultFailure("prepare", "The upload ticket has no valid upload_id.");
        }
        return record(evidenceUploadId, completeSignal);
      },
    })) as RunDetailOut;
  } catch (error) {
    throw failure("record", error);
  }
}

export function useRecordManualResult(runId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ input, ...options }: { input: ManualResultInput } & ManualResultOptions) =>
      recordManualResult(runId, input, options),
    onSuccess: async (detail) => {
      client.setQueryData(queryKeys.runs.detail(runId), detail);
      await Promise.all([
        invalidateRuns(client),
        // The screenshot or log counts against the storage quota.
        client.invalidateQueries({ queryKey: queryKeys.account.all }),
      ]);
    },
  });
}

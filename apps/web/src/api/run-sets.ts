/**
 * Run sets (PRD F7, F8, F10, F11): the owner's run sets and their coverage
 * matrix, queue processing while a run set page is open (ADR 0006), exports,
 * share links and manifest imports, plus the read-only views through a share
 * link and the public demonstration run set.
 *
 * Every shape is an alias of @coverage/api-types, generated from
 * apps/api/openapi.json. The browser never computes coverage: matrices and
 * their fractions are rendered exactly as the API sends them.
 */
import type { components } from "@coverage/api-types";
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { formatSize } from "../lib/format";
import {
  ApiError,
  describeApiError,
  getJson,
  openSignedDownload,
  saveBlob,
  sendJson,
} from "./client";
import { batchMoved, useProcessingLoop, type BatchOut, type ProcessingState } from "./processing";
import { queryKeys, withQuery } from "./query-keys";
import {
  ACTIVE_RUN_STATUSES,
  RUNS_PAGE_SIZE,
  isActive,
  loadedRuns,
  nextRunsOffset,
  runParams,
  type ManifestOut,
  type RunDetailOut,
  type RunFilters,
  type RunOut,
  type RunPage,
  type RunStatus,
} from "./runs";

type Schemas = components["schemas"];

// Run types and facts live in runs.ts; they are re-exported for the run-set pages.
export type { BatchOut, ManifestOut, ProcessingState, RunDetailOut, RunOut, RunStatus };
export { ACTIVE_RUN_STATUSES };
export type ProfileOut = Schemas["ProfileOut"];
export type PlanOut = Schemas["PlanOut"];
export type PlanSourceOut = Schemas["PlanSourceOut"];
export type SkippedOut = Schemas["SkippedOut"];
export type RunSetOut = Schemas["RunSetOut"];
export type RunSetPage = Schemas["RunSetPage"];
export type RunSetCreate = Schemas["RunSetCreate"];
export type RunSetProcessOut = Schemas["RunSetProcessOut"];
export type ShareLinkOut = Schemas["ShareLinkOut"];
export type ShareLinkCreated = Schemas["ShareLinkCreated"];
export type ShareLinksOut = Schemas["ShareLinksOut"];
export type SharedRunSetOut = Schemas["SharedRunSetOut"];
export type DemoRunSetOut = Schemas["DemoRunSetOut"];
export type ImportPlanOut = Schemas["ImportPlanOut"];
export type ImportPlanItemOut = Schemas["ImportPlanItemOut"];
export type ImportOut = Schemas["ImportOut"];
export type CatalogOut = Schemas["CatalogOut"];
export type CatalogEntryOut = Schemas["CatalogEntryOut"];
export type VerifierOut = Schemas["VerifierOut"];
export type VerifiersOut = Schemas["VerifiersOut"];
export type ContainerOut = Schemas["ContainerOut"];
export type ContainerPage = Schemas["ContainerPage"];
export type MatrixOut = Schemas["MatrixOut"];

/** One hash algorithm and one signature form: the unit a coverage matrix is measured in. */
export type Profile = ProfileOut;

// --- run set facts ---------------------------------------------------------------------------

/** Every run status in the order the page lists them. */
export const RUN_STATUSES = [
  "finished",
  "running",
  "queued",
  "pending",
  "awaiting_manual",
  "awaiting_import",
] as const satisfies readonly RunStatus[];

export const RUN_STATUS_LABELS: Readonly<Record<RunStatus, string>> = {
  pending: "Waiting for a queue slot",
  queued: "Queued",
  running: "Running",
  finished: "Finished",
  awaiting_manual: "Awaiting manual result",
  awaiting_import: "Awaiting import",
};

/** Runs of a run set in one status, as the API counted them. */
export function statusCount(runSet: Pick<RunSetOut, "status_counts">, status: RunStatus): number {
  return runSet.status_counts[status] ?? 0;
}

/** Runs the queue still has to process; while above zero the page keeps processing. */
export function activeRunCount(runSet: Pick<RunSetOut, "status_counts">): number {
  return ACTIVE_RUN_STATUSES.reduce((sum, status) => sum + statusCount(runSet, status), 0);
}

/** True when any status count differs, for example after a batch another page ran. */
export function statusCountsChanged(
  before: Pick<RunSetOut, "status_counts" | "run_count">,
  after: Pick<RunSetOut, "status_counts" | "run_count">,
): boolean {
  return (
    before.run_count !== after.run_count ||
    RUN_STATUSES.some((status) => statusCount(before, status) !== statusCount(after, status))
  );
}

export function sameProfile(a: Profile, b: Profile): boolean {
  return a.hash_algorithm === b.hash_algorithm && a.signature_form === b.signature_form;
}

export function planHasProfile(plan: PlanOut, profile: Profile): boolean {
  return plan.profiles.some((planned) => sameProfile(planned, profile));
}

const runSetPath = (id: number) => `/api/run-sets/${String(id)}`;

// --- the owner's run sets ----------------------------------------------------------------------

export interface PageParams {
  limit: number;
  offset: number;
}

export function useRunSets(params: PageParams, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runSets.list({ ...params }),
    queryFn: ({ signal }) => getJson<RunSetPage>(withQuery("/api/run-sets", { ...params }), signal),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export function useRunSet(id: number, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runSets.detail(id),
    queryFn: ({ signal }) => getJson<RunSetOut>(runSetPath(id), signal),
    enabled,
  });
}

export function useRunSetMatrix(id: number, profile: Profile, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runSets.matrix(id, { ...profile }),
    queryFn: ({ signal }) =>
      getJson<MatrixOut>(withQuery(`${runSetPath(id)}/matrix`, { ...profile }), signal),
    enabled,
  });
}

function invalidateRunSet(client: QueryClient, id: number): void {
  void client.invalidateQueries({ queryKey: queryKeys.runSets.detail(id) });
  void client.invalidateQueries({ queryKey: queryKeys.runSets.matrices(id) });
  void client.invalidateQueries({ queryKey: queryKeys.runSets.lists() });
}

export function useCreateRunSet() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RunSetCreate) => sendJson<RunSetOut>("POST", "/api/run-sets", body),
    onSuccess: (runSet) => {
      client.setQueryData(queryKeys.runSets.detail(runSet.id), runSet);
      void client.invalidateQueries({ queryKey: queryKeys.runSets.lists() });
      // Mutated containers and runs count against the quota shown on the account page.
      void client.invalidateQueries({ queryKey: queryKeys.account.all });
    },
  });
}

export function useDeleteRunSet() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => sendJson<null>("DELETE", runSetPath(id)),
    onSuccess: (_, id) => {
      client.removeQueries({ queryKey: queryKeys.runSets.detail(id) });
      client.removeQueries({ queryKey: queryKeys.runSets.matrices(id) });
      client.removeQueries({ queryKey: queryKeys.runSets.shareLinks(id) });
      void client.invalidateQueries({ queryKey: queryKeys.runSets.lists() });
    },
  });
}

// --- queue processing while the page is open (ADR 0006) ---------------------------------------

/**
 * While the run set has runs to process, calls `POST /api/run-sets/{id}/process`
 * (one short batch of this run set's own queue; processing.ts sets the pace),
 * stores the run set it returns and refreshes the matrix, the run set lists and
 * the runs list whenever runs moved. A busy answer (202: a batch of this run
 * set already runs, for example in another tab) is not a failure; its run set
 * still counts, so the matrix is refreshed when that other batch moved runs.
 */
export function useRunSetProcessing(runSetId: number, active: boolean): ProcessingState {
  const client = useQueryClient();
  return useProcessingLoop(`run-set-${String(runSetId)}`, active, async (signal) => {
    const out = await sendJson<RunSetProcessOut>(
      "POST",
      `${runSetPath(runSetId)}/process`,
      undefined,
      signal,
    );
    // A function, so each check reads the signal again after an await.
    const stopped = () => signal.aborted;
    const detailKey = queryKeys.runSets.detail(runSetId);
    const before = client.getQueryData<RunSetOut>(detailKey);
    const moved =
      batchMoved(out.batch) || (before !== undefined && statusCountsChanged(before, out.run_set));
    const outcome = {
      busy: out.busy,
      batch: out.batch,
      moved,
      more: activeRunCount(out.run_set) > 0,
    };
    if (stopped()) return outcome;
    client.setQueryData(detailKey, out.run_set);
    if (moved) {
      // A matrix read still in flight started before this batch; a first fetch
      // without data ignores invalidation, so cancel it and read again.
      const matrixKey = queryKeys.runSets.matrices(runSetId);
      await client.cancelQueries({ queryKey: matrixKey });
      void client.invalidateQueries({ queryKey: matrixKey });
      if (stopped()) return outcome;
      void client.invalidateQueries({ queryKey: queryKeys.runSets.lists() });
      // The runs page lists the same runs.
      void client.invalidateQueries({ queryKey: queryKeys.runs.all });
    }
    return outcome;
  });
}

// --- exports and share links -------------------------------------------------------------------

export interface ExportTarget {
  csvPath: string;
  jsonPath: string;
  /** File name stem used when the server sends none, for example "run-set-3". */
  stem: string;
  /** Headers of the export request, for example a share link's X-Share-Token. */
  headers?: Readonly<Record<string, string>>;
}

export function runSetExports(id: number): ExportTarget {
  return {
    csvPath: `${runSetPath(id)}/export.csv`,
    jsonPath: `${runSetPath(id)}/export.json`,
    stem: `run-set-${String(id)}`,
  };
}

export function useShareLinks(runSetId: number, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runSets.shareLinks(runSetId),
    queryFn: ({ signal }) => getJson<ShareLinksOut>(`${runSetPath(runSetId)}/share-links`, signal),
    enabled,
  });
}

export function useCreateShareLink(runSetId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (allowRerun: boolean) =>
      sendJson<ShareLinkCreated>("POST", `${runSetPath(runSetId)}/share-links`, {
        allow_rerun: allowRerun,
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.runSets.shareLinks(runSetId) });
    },
  });
}

export function useRevokeShareLink(runSetId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (linkId: number) =>
      sendJson<ShareLinkOut>("DELETE", `${runSetPath(runSetId)}/share-links/${String(linkId)}`),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.runSets.shareLinks(runSetId) });
    },
  });
}

/** The address an examiner opens. The token stays in the fragment, which browsers never send. */
export function shareUrl(token: string, origin: string = window.location.origin): string {
  return `${origin}/share#${token}`;
}

// --- a run set opened through a share link -----------------------------------------------------

/**
 * The request header that carries a share link's token. The token never goes
 * into a URL, neither path nor query: platform request logs record URLs, and
 * the api logs route templates only, so a header reaches no log.
 */
export const SHARE_TOKEN_HEADER = "X-Share-Token";

/** The headers of every /api/shared request. */
export function shareTokenHeaders(token: string): Readonly<Record<string, string>> {
  return { [SHARE_TOKEN_HEADER]: token };
}

const SHARED_POLL_MS = 15_000;

function sharedPath(path: string, params: Parameters<typeof withQuery>[1] = {}): string {
  return withQuery(`/api/shared/${path}`, params);
}

function getShared<T>(token: string, path: string, signal?: AbortSignal): Promise<T> {
  return getJson<T>(path, signal, shareTokenHeaders(token));
}

export function sharedExports(token: string, runSetId: number): ExportTarget {
  return {
    csvPath: sharedPath("export.csv"),
    jsonPath: sharedPath("export.json"),
    stem: `run-set-${String(runSetId)}`,
    headers: shareTokenHeaders(token),
  };
}

/**
 * The shared run set. Examiners cannot trigger processing; while runs are
 * waiting (after a re-run) the page re-reads every 15 s and the minute schedule
 * processes them.
 */
export function useSharedRunSet(token: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.shared.runSet(token),
    queryFn: ({ signal }) => getShared<SharedRunSetOut>(token, sharedPath("run-set"), signal),
    enabled,
    refetchInterval: (query) => {
      const data = query.state.data;
      return data !== undefined && activeRunCount(data.run_set) > 0 ? SHARED_POLL_MS : false;
    },
  });
}

export function useSharedMatrix(token: string, profile: Profile, enabled = true, poll = false) {
  return useQuery({
    queryKey: queryKeys.shared.matrix(token, { ...profile }),
    queryFn: ({ signal }) =>
      getShared<MatrixOut>(token, sharedPath("matrix", { ...profile }), signal),
    enabled,
    refetchInterval: poll ? SHARED_POLL_MS : false,
  });
}

/** Filters of the shared run list: those of the runs page without the run set. */
export type SharedRunFilters = Omit<RunFilters, "runSetId">;

/**
 * Every run of the shared run set, examiners' re-runs included, newest first,
 * in pages; re-reads every 15 s while a loaded run is queued or running.
 */
export function useSharedRuns(token: string, filters: SharedRunFilters, enabled = true) {
  const params = runParams(filters);
  const query = useInfiniteQuery({
    queryKey: queryKeys.shared.runs(token, params),
    queryFn: ({ pageParam, signal }) =>
      getShared<RunPage>(
        token,
        sharedPath("runs", { ...params, limit: RUNS_PAGE_SIZE, offset: pageParam }),
        signal,
      ),
    initialPageParam: 0,
    getNextPageParam: nextRunsOffset,
    enabled,
    refetchInterval: (current) =>
      loadedRuns(current.state.data).some((run) => isActive(run.status)) ? SHARED_POLL_MS : false,
  });
  const total = query.data?.pages.at(-1)?.total ?? 0;
  return { ...query, runs: loadedRuns(query.data), total };
}

/** One run of the shared run set with its manifest; re-reads every 15 s while it waits. */
export function useSharedRun(token: string, runId: number | null) {
  return useQuery({
    queryKey: queryKeys.shared.run(token, runId),
    queryFn: ({ signal }) =>
      getShared<RunDetailOut>(token, sharedPath(`runs/${String(runId)}`), signal),
    enabled: runId !== null,
    refetchInterval: (current) =>
      current.state.data !== undefined && isActive(current.state.data.status)
        ? SHARED_POLL_MS
        : false,
  });
}

/** Downloads the screenshot or log of a manual run of the shared run set. */
export async function downloadSharedAttachment(token: string, runId: number): Promise<void> {
  await openSignedDownload(
    sharedPath(`runs/${String(runId)}/attachment`),
    shareTokenHeaders(token),
  );
}

/**
 * Why the api would refuse an examiner's re-run of this run (rerun_not_supported),
 * as far as the run and the verifier list tell: it is an examiner's re-run, or
 * its verifier is not one the service runs (manual and imported runs). Null
 * when the api would accept it, or when only the api can tell: whether the run
 * was already re-run through this link (rerun_exists) only the api knows.
 */
export type SharedRerunRefusal = "examiner_rerun" | "not_in_service";

export function sharedRerunRefusal(
  run: Pick<RunOut, "requested_by_owner" | "manual" | "imported" | "status" | "verifier">,
  verifiers: readonly Pick<VerifierOut, "key" | "runs_in_service">[] | undefined,
): SharedRerunRefusal | null {
  if (!run.requested_by_owner) return "examiner_rerun";
  const listed = verifiers?.find((verifier) => verifier.key === run.verifier.key);
  if (
    run.manual ||
    run.imported ||
    run.verifier.mode === "manual" ||
    run.status === "awaiting_manual" ||
    run.status === "awaiting_import" ||
    listed?.runs_in_service === false
  ) {
    return "not_in_service";
  }
  return null;
}

/** What the share page says about a refused re-run, by the api's error code. */
export const SHARED_RERUN_ERRORS: Readonly<Record<string, string>> = {
  rerun_not_allowed: "This share link does not allow re-runs.",
  rerun_not_supported:
    "This run cannot be re-run through a share link. Only runs the owner requested, of a verifier the service runs itself, can be re-run; manual and imported runs and re-runs by examiners cannot.",
  rerun_exists:
    "This run was already re-run through this share link. Each run can be re-run once per link; the re-run is listed under Runs.",
  share_link_invalid: "This share link does not exist or has been revoked.",
};

/** Why an examiner's re-run failed, in one sentence that never names the token. */
export function sharedRerunErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.code !== null) {
    const known = SHARED_RERUN_ERRORS[error.code];
    if (known !== undefined) return known;
  }
  return describeApiError(error);
}

export function useRerunSharedRun(token: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) =>
      sendJson<RunOut>(
        "POST",
        sharedPath(`runs/${String(runId)}/rerun`),
        undefined,
        undefined,
        shareTokenHeaders(token),
      ),
    onSuccess: () => {
      // The re-run is listed with the run set's runs; it never becomes a matrix cell.
      void client.invalidateQueries({ queryKey: queryKeys.shared.runSet(token) });
      void client.invalidateQueries({ queryKey: queryKeys.shared.runLists(token) });
      // It counts against the examiner's own quota.
      void client.invalidateQueries({ queryKey: queryKeys.account.all });
    },
  });
}

// --- the public demonstration run set (F11) ------------------------------------------------------

export const DEMO_EXPORTS: ExportTarget = {
  csvPath: "/api/demo/export.csv",
  jsonPath: "/api/demo/export.json",
  stem: "demonstration-run-set",
};

export function useDemoRunSet(enabled = true) {
  return useQuery({
    queryKey: queryKeys.demo.runSet(),
    queryFn: ({ signal }) => getJson<DemoRunSetOut>("/api/demo", signal),
    enabled,
  });
}

export function useDemoMatrix(profile: Profile, enabled = true) {
  return useQuery({
    queryKey: queryKeys.demo.matrix({ ...profile }),
    queryFn: ({ signal }) =>
      getJson<MatrixOut>(withQuery("/api/demo/matrix", { ...profile }), signal),
    enabled,
  });
}

export function useDemoRun(runId: number | null) {
  return useQuery({
    queryKey: queryKeys.demo.run(runId),
    queryFn: ({ signal }) => getJson<RunDetailOut>(`/api/demo/runs/${String(runId)}`, signal),
    enabled: runId !== null,
  });
}

// --- reference data and the sources a run set can use --------------------------------------------

export function useMutationCatalog(profile: Profile) {
  return useQuery({
    queryKey: queryKeys.reference.catalog({ ...profile }),
    queryFn: ({ signal }) => getJson<CatalogOut>(withQuery("/api/catalog", { ...profile }), signal),
    staleTime: Infinity,
  });
}

export function useVerifiers() {
  return useQuery({
    queryKey: queryKeys.reference.verifiers(),
    queryFn: ({ signal }) => getJson<VerifiersOut>("/api/verifiers", signal),
    staleTime: 5 * 60_000,
  });
}

/** The 200 newest containers of the signed-in user, from which run set sources are chosen. */
export const SOURCE_CONTAINER_LIMIT = 200;

export function useSourceContainers(enabled = true) {
  const params = { limit: SOURCE_CONTAINER_LIMIT, offset: 0 };
  return useQuery({
    queryKey: queryKeys.containers.list(params),
    queryFn: ({ signal }) => getJson<ContainerPage>(withQuery("/api/containers", params), signal),
    enabled,
  });
}

// --- manifests made outside the service (F6, ADR 0006) -------------------------------------------

/** IMPORT_BODY_LIMIT of the API (apps/api routes/common.py): 4 MiB. */
export const MANIFEST_FILE_LIMIT = 4 * 1024 * 1024;
/** ImportIn accepts 1 to 500 manifests. */
export const MANIFEST_COUNT_LIMIT = 500;

export function useImportPlan(runSetId: number, enabled = true) {
  return useQuery({
    queryKey: queryKeys.runSets.importPlan(runSetId),
    queryFn: ({ signal }) => getJson<ImportPlanOut>(`${runSetPath(runSetId)}/import-plan`, signal),
    enabled,
  });
}

/**
 * Reads the file `coverage-lab execute-plan` writes (`{"manifests": [...]}`),
 * or a bare list of manifests. Throws an Error whose message says what is wrong.
 */
export function parseManifestFile(text: string): Record<string, unknown>[] {
  let document: unknown;
  try {
    document = JSON.parse(text) as unknown;
  } catch {
    throw new Error("The file is not JSON. Choose the manifests file that execute-plan wrote.");
  }
  const list: unknown =
    typeof document === "object" && document !== null && !Array.isArray(document)
      ? (document as Record<string, unknown>).manifests
      : document;
  if (!Array.isArray(list)) {
    throw new Error('The file has no "manifests" list. Choose the file that execute-plan wrote.');
  }
  if (list.length === 0) throw new Error("The file lists no manifests.");
  if (list.length > MANIFEST_COUNT_LIMIT) {
    throw new Error(
      `The file lists ${String(list.length)} manifests; one import takes at most ${String(MANIFEST_COUNT_LIMIT)}.`,
    );
  }
  const manifests: Record<string, unknown>[] = [];
  for (const [index, item] of list.entries()) {
    if (typeof item !== "object" || item === null || Array.isArray(item)) {
      throw new Error(`Manifest ${String(index)} is not an object.`);
    }
    manifests.push(item as Record<string, unknown>);
  }
  return manifests;
}

/**
 * Reads a manifests file in the browser: the size limit first (it is sent to
 * the api as JSON, under the 4 MiB request limit), then parseManifestFile.
 * Throws an Error whose message says what is wrong.
 */
export async function readManifestsFile(file: File): Promise<Record<string, unknown>[]> {
  if (file.size === 0) throw new Error("The file is empty.");
  if (file.size > MANIFEST_FILE_LIMIT) {
    throw new Error(
      `The file is ${formatSize(file.size, "up")}; the limit is ${formatSize(MANIFEST_FILE_LIMIT)}.`,
    );
  }
  return parseManifestFile(await file.text());
}

/** The refusals listed in an `import_rejected` error, by manifest index. */
export function importProblems(error: unknown): { index: number; reason: string }[] {
  if (!(error instanceof ApiError) || error.details === null || Array.isArray(error.details)) {
    return [];
  }
  const problems = error.details.problems;
  if (!Array.isArray(problems)) return [];
  return problems.flatMap((problem: unknown) => {
    if (typeof problem !== "object" || problem === null) return [];
    const { index, reason } = problem as Record<string, unknown>;
    return typeof index === "number" && typeof reason === "string" ? [{ index, reason }] : [];
  });
}

export function useImportManifests(runSetId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (manifests: Record<string, unknown>[]) =>
      sendJson<ImportOut>("POST", `${runSetPath(runSetId)}/imports`, { manifests }),
    onSuccess: () => {
      invalidateRunSet(client, runSetId);
      void client.invalidateQueries({ queryKey: queryKeys.runSets.importPlan(runSetId) });
      void client.invalidateQueries({ queryKey: queryKeys.runs.all });
      void client.invalidateQueries({ queryKey: queryKeys.demo.all });
    },
  });
}

/** The import plan as a file for `coverage-lab execute-plan`. */
export function saveImportPlan(plan: ImportPlanOut): string {
  const fileName = `import-plan-run-set-${String(plan.run_set_id)}.json`;
  saveBlob(
    new Blob([`${JSON.stringify(plan, null, 2)}\n`], { type: "application/json" }),
    fileName,
  );
  return fileName;
}

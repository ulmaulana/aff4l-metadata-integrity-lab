/**
 * Typed functions for every HTTP endpoint of apps/api. All calls go through
 * apiFetch so cookies, CSRF headers, same-origin checks and typed errors apply
 * uniformly.
 */

import type { HashAlgorithm } from "../lib/hash";
import { apiFetch } from "./client";
import type {
  AccountExportOut,
  AccountOut,
  AdminUserPage,
  ApplicabilityOut,
  AuditPage,
  CatalogOut,
  ContainerOrigin,
  ContainerOut,
  ContainerPage,
  DeletionOut,
  DemoRunSetOut,
  DiffOut,
  DownloadOut,
  FieldsOut,
  HashImpactsOut,
  ImportOut,
  ImportPlanOut,
  InspectorOut,
  LoginIn,
  ManualResultIn,
  MatrixOut,
  MeOut,
  MemberComparisonOut,
  MutationCreate,
  MutationCreated,
  MutationId,
  MutationOut,
  MutationPage,
  PasswordChangeIn,
  PasswordChangeOut,
  ProvidersOut,
  QueueStatusOut,
  RegisterIn,
  Result,
  RunDetailOut,
  RunOut,
  RunPage,
  RunSetCreate,
  RunSetOut,
  RunSetPage,
  RunSetProcessOut,
  RunStatus,
  SamplesOut,
  ShareLinkCreated,
  ShareLinkOut,
  ShareLinksOut,
  SharedRunSetOut,
  SignatureForm,
  SignOutOut,
  UserOut,
  VerifierHealthOut,
  VerifiersOut,
} from "./types";
import { resolveUploadUrl } from "./uploads";

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded === "" ? "" : `?${encoded}`;
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await apiFetch(path, signal === undefined ? {} : { signal })) as T;
}

async function postJson<T>(path: string, json?: unknown): Promise<T> {
  return (await apiFetch(
    path,
    json === undefined ? { method: "POST" } : { method: "POST", json },
  )) as T;
}

async function deleteJson<T>(path: string): Promise<T> {
  return (await apiFetch(path, { method: "DELETE" })) as T;
}

/** Opens a signed download URL after verifying its origin matches the policy. */
export function openSignedDownload(ticket: DownloadOut): void {
  const url = resolveUploadUrl(ticket.url);
  const link = document.createElement("a");
  link.href = url.href;
  link.download = ticket.file_name;
  link.rel = "noopener noreferrer";
  document.body.append(link);
  link.click();
  link.remove();
}

/** Downloads a JSON object directly in the browser without round-tripping again. */
export function downloadJsonFile(data: unknown, fileName: string): void {
  const blob = new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}

// --- auth & account ----------------------------------------------------------

export const getMe = (signal?: AbortSignal) => getJson<MeOut>("/api/me", signal);
export const listSignInProviders = (signal?: AbortSignal) =>
  getJson<ProvidersOut>("/api/auth/providers", signal);
export const registerAccount = (body: RegisterIn) => postJson<MeOut>("/api/auth/register", body);
export const signInLocal = (body: LoginIn) => postJson<MeOut>("/api/auth/login", body);
export const changePassword = (body: PasswordChangeIn) =>
  postJson<PasswordChangeOut>("/api/account/password", body);
export const signOut = () => postJson<SignOutOut>("/api/auth/logout");
export const signOutEverywhere = () => postJson<SignOutOut>("/api/auth/logout-everywhere");

export const getAccount = (signal?: AbortSignal) => getJson<AccountOut>("/api/account", signal);
export const exportAccountData = () => getJson<AccountExportOut>("/api/account/export");
export const deleteAccount = () => deleteJson<DeletionOut>("/api/account");

// --- reference ---------------------------------------------------------------

export const listMutationCatalog = (
  hashAlgorithm: HashAlgorithm = "sha256",
  signatureForm: SignatureForm = "cms",
  signal?: AbortSignal,
) =>
  getJson<CatalogOut>(
    `/api/catalog${query({ hash_algorithm: hashAlgorithm, signature_form: signatureForm })}`,
    signal,
  );

export const listVerifiers = (signal?: AbortSignal) =>
  getJson<VerifiersOut>("/api/verifiers", signal);

export const listSampleFiles = (signal?: AbortSignal) =>
  getJson<SamplesOut>("/api/samples", signal);

// --- containers --------------------------------------------------------------

export const listContainers = (
  params: { origin?: ContainerOrigin; limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<ContainerPage>(`/api/containers${query(params)}`, signal);

export const getContainer = (id: number, signal?: AbortSignal) =>
  getJson<ContainerOut>(`/api/containers/${String(id)}`, signal);

export const deleteContainer = (id: number) => deleteJson<null>(`/api/containers/${String(id)}`);

export interface BuildContainerOptions {
  name?: string;
  signature: "cms" | "raw" | "none";
  keyType: "rsa-2048" | "ecdsa-p256" | "ed25519";
  secondary: boolean;
  hashAlgorithms: HashAlgorithm[];
  files?: File[];
  chainPem?: File | null;
  keyPem?: File | null;
  keyPassword?: string;
}

export async function buildContainer(options: BuildContainerOptions): Promise<ContainerOut> {
  const form = new FormData();
  if (options.name !== undefined && options.name.trim() !== "") {
    form.set("name", options.name.trim());
  }
  form.set("signature", options.signature);
  form.set("key_type", options.keyType);
  form.set("secondary", options.secondary ? "true" : "false");
  for (const algorithm of options.hashAlgorithms) {
    form.append("hash_algorithms", algorithm);
  }
  for (const file of options.files ?? []) {
    form.append("files", file);
  }
  if (options.chainPem != null) form.set("chain_pem", options.chainPem);
  if (options.keyPem != null) form.set("key_pem", options.keyPem);
  if (options.keyPassword !== undefined && options.keyPassword !== "") {
    form.set("key_password", options.keyPassword);
  }
  return (await apiFetch("/api/containers/build", { method: "POST", body: form })) as ContainerOut;
}

export const inspectContainer = (id: number, signal?: AbortSignal) =>
  getJson<InspectorOut>(`/api/containers/${String(id)}/inspection`, signal);

export const listEditableFields = (id: number, member: string, signal?: AbortSignal) =>
  getJson<FieldsOut>(`/api/containers/${String(id)}/fields${query({ member })}`, signal);

export const listApplicability = (
  id: number,
  hashAlgorithm: HashAlgorithm,
  signatureForm: SignatureForm,
  signal?: AbortSignal,
) =>
  getJson<ApplicabilityOut>(
    `/api/containers/${String(id)}/applicability${query({
      hash_algorithm: hashAlgorithm,
      signature_form: signatureForm,
    })}`,
    signal,
  );

export const getContainerDownloadUrl = (id: number) =>
  getJson<DownloadOut>(`/api/containers/${String(id)}/download`);

// --- mutations & diff --------------------------------------------------------

export const listMutations = (
  params: { source_container_id?: number; limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<MutationPage>(`/api/mutations${query(params)}`, signal);

export const createMutation = (body: MutationCreate) =>
  postJson<MutationCreated>("/api/mutations", body);

export const getMutation = (id: number, signal?: AbortSignal) =>
  getJson<MutationOut>(`/api/mutations/${String(id)}`, signal);

export const compareMutationMembers = (id: number, signal?: AbortSignal) =>
  getJson<MemberComparisonOut>(`/api/mutations/${String(id)}/members`, signal);

export const getMutationDiff = (id: number, member: string, signal?: AbortSignal) =>
  getJson<DiffOut>(`/api/mutations/${String(id)}/diff${query({ member })}`, signal);

export const getMutationHashImpact = (id: number, signal?: AbortSignal) =>
  getJson<HashImpactsOut>(`/api/mutations/${String(id)}/hash-impact`, signal);

// --- runs --------------------------------------------------------------------

export interface RunListParams {
  result?: Result;
  verifier?: string;
  mutation?: MutationId;
  mutation_id?: number;
  status?: RunStatus;
  run_set_id?: number;
  limit?: number;
  offset?: number;
}

export const listRuns = (params: RunListParams = {}, signal?: AbortSignal) =>
  getJson<RunPage>(`/api/runs${query({ ...params })}`, signal);

export const getRun = (id: number, signal?: AbortSignal) =>
  getJson<RunDetailOut>(`/api/runs/${String(id)}`, signal);

export const rerunRun = (id: number) => postJson<RunOut>(`/api/runs/${String(id)}/rerun`);

export const recordManualResult = (id: number, body: ManualResultIn) =>
  postJson<RunDetailOut>(`/api/runs/${String(id)}/manual-result`, body);

export const getRunAttachmentDownloadUrl = (id: number) =>
  getJson<DownloadOut>(`/api/runs/${String(id)}/attachment`);

// --- run sets, sharing & imports ---------------------------------------------

export const listRunSets = (
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<RunSetPage>(`/api/run-sets${query(params)}`, signal);

export const createRunSet = (body: RunSetCreate) => postJson<RunSetOut>("/api/run-sets", body);

export const getRunSet = (id: number, signal?: AbortSignal) =>
  getJson<RunSetOut>(`/api/run-sets/${String(id)}`, signal);

export const deleteRunSet = (id: number) => deleteJson<null>(`/api/run-sets/${String(id)}`);

export const getRunSetMatrix = (
  id: number,
  hashAlgorithm: HashAlgorithm,
  signatureForm: SignatureForm,
  signal?: AbortSignal,
) =>
  getJson<MatrixOut>(
    `/api/run-sets/${String(id)}/matrix${query({
      hash_algorithm: hashAlgorithm,
      signature_form: signatureForm,
    })}`,
    signal,
  );

export const processRunSet = (id: number) =>
  postJson<RunSetProcessOut>(`/api/run-sets/${String(id)}/process`);

export const listShareLinks = (runSetId: number, signal?: AbortSignal) =>
  getJson<ShareLinksOut>(`/api/run-sets/${String(runSetId)}/share-links`, signal);

export const createShareLink = (runSetId: number, allowRerun: boolean) =>
  postJson<ShareLinkCreated>(`/api/run-sets/${String(runSetId)}/share-links`, {
    allow_rerun: allowRerun,
  });

export const revokeShareLink = (runSetId: number, linkId: number) =>
  deleteJson<ShareLinkOut>(`/api/run-sets/${String(runSetId)}/share-links/${String(linkId)}`);

export const getRunSetImportPlan = (runSetId: number, signal?: AbortSignal) =>
  getJson<ImportPlanOut>(`/api/run-sets/${String(runSetId)}/import-plan`, signal);

export const importRunSetManifests = (runSetId: number, manifests: Record<string, unknown>[]) =>
  postJson<ImportOut>(`/api/run-sets/${String(runSetId)}/imports`, { manifests });

// --- shared run set ----------------------------------------------------------

export const getSharedRunSet = (token: string, signal?: AbortSignal) =>
  getJson<SharedRunSetOut>(`/api/shared/run-set${query({ token })}`, signal);

export const getSharedMatrix = (
  token: string,
  hashAlgorithm: HashAlgorithm,
  signatureForm: SignatureForm,
  signal?: AbortSignal,
) =>
  getJson<MatrixOut>(
    `/api/shared/matrix${query({
      token,
      hash_algorithm: hashAlgorithm,
      signature_form: signatureForm,
    })}`,
    signal,
  );

export const listSharedRuns = (
  token: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<RunPage>(`/api/shared/runs${query({ token, ...params })}`, signal);

export const getSharedRun = (token: string, runId: number, signal?: AbortSignal) =>
  getJson<RunDetailOut>(`/api/shared/runs/${String(runId)}${query({ token })}`, signal);

export const rerunSharedRun = (token: string, runId: number) =>
  postJson<RunOut>(`/api/shared/runs/${String(runId)}/rerun${query({ token })}`);

// --- public demo -------------------------------------------------------------

export const getDemoRunSet = (signal?: AbortSignal) => getJson<DemoRunSetOut>("/api/demo", signal);

export const getDemoMatrix = (
  hashAlgorithm: HashAlgorithm,
  signatureForm: SignatureForm,
  signal?: AbortSignal,
) =>
  getJson<MatrixOut>(
    `/api/demo/matrix${query({ hash_algorithm: hashAlgorithm, signature_form: signatureForm })}`,
    signal,
  );

export const listDemoRuns = (
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<RunPage>(`/api/demo/runs${query(params)}`, signal);

export const getDemoRun = (runId: number, signal?: AbortSignal) =>
  getJson<RunDetailOut>(`/api/demo/runs/${String(runId)}`, signal);

// --- admin -------------------------------------------------------------------

export const getQueueStatus = (signal?: AbortSignal) =>
  getJson<QueueStatusOut>("/api/admin/queue", signal);

export const getVerifierHealth = (signal?: AbortSignal) =>
  getJson<VerifierHealthOut>("/api/admin/verifiers", signal);

export const listAdminUsers = (
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<AdminUserPage>(`/api/admin/users${query(params)}`, signal);

export const suspendUser = (userId: number) =>
  postJson<UserOut>(`/api/admin/users/${String(userId)}/suspend`);

export const unsuspendUser = (userId: number) =>
  postJson<UserOut>(`/api/admin/users/${String(userId)}/unsuspend`);

export const deleteUserData = (userId: number) =>
  deleteJson<DeletionOut>(`/api/admin/users/${String(userId)}`);

export const listAuditEvents = (
  params: { action?: string; limit?: number; offset?: number } = {},
  signal?: AbortSignal,
) => getJson<AuditPage>(`/api/admin/audit${query(params)}`, signal);

export const getDemoImportPlan = (signal?: AbortSignal) =>
  getJson<ImportPlanOut>("/api/admin/demo/import-plan", signal);

export const importDemoManifests = (manifests: Record<string, unknown>[]) =>
  postJson<ImportOut>("/api/admin/demo/imports", { manifests });

/**
 * API shapes used by the web app. These mirror the response models in
 * apps/api/src/coverage_api/schemas.py (and apps/api/openapi.json) under the
 * same names, so each becomes a direct alias once @coverage/api-types is
 * generated with pnpm 10.19.
 */

import type { HashAlgorithm } from "../lib/hash";

export type SignatureForm = "cms" | "raw";

export type MutationId =
  "M1" | "M2" | "M3" | "M4" | "M5" | "M6" | "M7" | "M8" | "M9" | "M10" | "M11" | "M12";

export type Result = "detected" | "missed" | "error" | "not_supported";

export type Verdict = "valid" | "invalid" | "error";

export type Support = "supported" | "not_supported" | "unknown";

export type AdapterMode = "automated" | "manual";

export type ContainerOrigin = "built" | "uploaded" | "mutated";

export type RunStatus =
  "pending" | "queued" | "running" | "finished" | "awaiting_manual" | "awaiting_import";

export type OAuthProvider = "github" | "google" | "local" | "system";

export type Role = "user" | "admin";

export type MemberRole =
  | "primary_metadata"
  | "secondary_metadata"
  | "hash_file"
  | "signature"
  | "certificate_chain"
  | "version"
  | "description"
  | "evidence"
  | "other";

export type CheckKind = "primary_hash" | "secondary_hash" | "signature" | "chain";

export type CheckOutcome = "match" | "mismatch" | "valid" | "invalid";

export interface ProfileOut {
  hash_algorithm: HashAlgorithm;
  signature_form: SignatureForm;
}

// --- accounts & auth ---------------------------------------------------------

export interface ProviderOut {
  provider: OAuthProvider;
  display_name: string;
  login_path: string;
}

export interface ProvidersOut {
  providers: ProviderOut[];
}

export interface UserOut {
  id: number;
  provider: OAuthProvider;
  username?: string | null;
  display_name: string;
  email: string | null;
  role: Role;
  is_admin: boolean;
  suspended: boolean;
  created_at: string;
}

export interface RegisterIn {
  username: string;
  password: string;
  display_name?: string | null;
}

export interface LoginIn {
  username: string;
  password: string;
}

export interface PasswordChangeIn {
  current_password: string;
  new_password: string;
}

export interface PasswordChangeOut {
  password_changed: boolean;
  other_sessions_ended: number;
}

export interface MeOut {
  signed_in: boolean;
  user: UserOut | null;
}

export interface UsageOut {
  storage_bytes: number;
  storage_bytes_limit: number;
  runs_today: number;
  runs_per_day_limit: number;
  queued_jobs: number;
  queued_jobs_limit: number;
  pending_runs: number;
}

export interface AccountOut {
  user: UserOut;
  usage: UsageOut;
}

export interface AccountExportOut {
  generated_at: string;
  notice: string;
  data: Record<string, unknown>;
}

export interface SignOutOut {
  signed_out: boolean;
  sessions_ended: number;
}

export interface DeletionOut {
  scheduled: boolean;
  message: string;
}

// --- reference data ----------------------------------------------------------

export interface CatalogEntryOut {
  id: MutationId;
  title: string;
  elements: string[];
  edits_value: boolean;
  baseline: boolean;
  covering: string[];
}

export interface CatalogOut {
  profile: ProfileOut;
  entries: CatalogEntryOut[];
}

export interface VerifierOut {
  key: string;
  display_name: string;
  version: string;
  mode: AdapterMode;
  runs_in_service: boolean;
  capability_confirmed: boolean;
  capability_source: string;
  protections: Record<string, Support>;
}

export interface VerifiersOut {
  verifiers: VerifierOut[];
}

export interface SampleFileOut {
  name: string;
  size: number;
  sha256: string;
}

export interface SamplesOut {
  files: SampleFileOut[];
}

// --- containers --------------------------------------------------------------

export interface BuildSummaryOut {
  volume_arn: string;
  digest: string;
  seed: string;
  created: string;
  hash_algorithms: HashAlgorithm[];
  secondary: boolean;
  signature_form: SignatureForm | null;
  signer_generated: boolean;
  tool: string;
}

export interface ContainerOut {
  id: number;
  display_name: string;
  digest: string;
  size: number;
  origin: ContainerOrigin;
  signature_form: SignatureForm | null;
  build_summary: BuildSummaryOut | null;
  created_at: string;
  expires_at: string | null;
}

export interface ContainerPage {
  items: ContainerOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface MemberOut {
  name: string;
  role: MemberRole;
  size: number;
  compressed: boolean;
  sha256: string;
  turtle: boolean;
}

export interface InspectionOut {
  digest: string;
  digest_bits: number[];
  size: number;
  volume_arn: string | null;
  members: MemberOut[];
}

export interface CheckOut {
  kind: CheckKind;
  member: string;
  outcome: CheckOutcome;
  label: string;
  detail: string;
  algorithm: string | null;
  recorded: string | null;
  computed: string | null;
  signature_form: SignatureForm | null;
}

export interface VerificationOut {
  valid: boolean;
  verifier: string;
  verifier_version: string;
  spec_revision: string;
  volume_arn: string | null;
  signature_forms: SignatureForm[];
  checks: CheckOut[];
  notes: string[];
  verified_at: string;
  openssl_version: string | null;
}

export interface TurtleSourceOut {
  member: string;
  role: MemberRole;
  text: string;
  line_count: number;
}

export interface InspectorOut {
  notice: string;
  container: ContainerOut;
  inspection: InspectionOut;
  verification: VerificationOut;
  sources: TurtleSourceOut[];
}

export interface FieldOut {
  index: number;
  line: number;
  column: number;
  subject: string | null;
  predicate: string;
  value: string;
  datatype: string | null;
  language: string | null;
  kind: string;
}

export interface FieldsOut {
  member: string;
  fields: FieldOut[];
}

export interface ApplicabilityItemOut {
  mutation: MutationId;
  applicable: boolean;
  reason: string | null;
}

export interface ApplicabilityOut {
  profile: ProfileOut;
  items: ApplicabilityItemOut[];
}

export interface DownloadOut {
  url: string;
  method: "GET";
  file_name: string;
  expires_at: string;
}

// --- mutations & diff --------------------------------------------------------

export interface MutationCreate {
  source_container_id: number;
  mutation: MutationId;
  hash_algorithm: HashAlgorithm;
  signature_form: SignatureForm;
  member?: string | null;
  field_index?: number | null;
  new_value?: string | null;
  algorithm?: HashAlgorithm | null;
  offset?: number | null;
  xor_mask?: number | null;
  verifiers?: string[];
  run_set_id?: number | null;
}

export interface MutationOut {
  id: number;
  catalog_id: MutationId;
  title: string;
  source_container_id: number;
  mutated_container_id: number;
  profile: ProfileOut;
  recipe: Record<string, unknown>;
  recipe_digest: string;
  changed_members: string[];
  created_at: string;
}

export interface MutationPage {
  items: MutationOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface MemberChangeOut {
  name: string;
  status: "unchanged" | "modified" | "added" | "removed";
  source_size: number | null;
  mutated_size: number | null;
  source_sha256: string | null;
  mutated_sha256: string | null;
}

export interface MemberComparisonOut {
  mutation_id: number;
  members: MemberChangeOut[];
}

export interface DiffLineOut {
  op: "equal" | "removed" | "added";
  source_line: number | null;
  mutated_line: number | null;
  text: string;
}

export interface DiffOut {
  mutation_id: number;
  member: string;
  lines: DiffLineOut[];
}

export interface HashImpactOut {
  member: string;
  recorded_in: string;
  algorithm: string;
  recorded: string;
  recomputed: string | null;
  match: boolean;
  recorded_bits: number[];
  recomputed_bits: number[] | null;
  differing_bits: number[] | null;
  differing_count: number | null;
}

export interface HashImpactsOut {
  mutation_id: number;
  source: HashImpactOut[];
  mutated: HashImpactOut[];
}

// --- runs --------------------------------------------------------------------

export interface VerifierRefOut {
  key: string;
  display_name: string;
  version: string;
  mode: AdapterMode;
}

export interface RunOut {
  id: number;
  run_set_id: number | null;
  mutation_id: number;
  catalog_id: MutationId;
  verifier: VerifierRefOut;
  profile: ProfileOut;
  status: RunStatus;
  manual: boolean;
  imported: boolean;
  result: Result | null;
  baseline_verdict: Verdict | null;
  capability_confirmed: boolean;
  requested_by_owner: boolean;
  rerun_of_id: number | null;
  created_at: string;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface RunPage {
  items: RunOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface CommandOut {
  argv: string[];
  exit_code: number | null;
  output: string;
  output_truncated: boolean;
  duration_ms: number;
  timed_out: boolean;
  sandboxed: boolean;
}

export interface ManifestOut {
  manifest_version: number;
  spec_revision: string;
  mutation: MutationId;
  recipe: Record<string, unknown>;
  recipe_digest: string;
  source_digest: string;
  container_digest: string;
  verifier: string;
  verifier_name: string;
  verifier_version: string;
  mode: AdapterMode;
  profile: ProfileOut;
  capability_confirmed: boolean;
  support: Support | null;
  verdict: Verdict;
  result: Result | null;
  baseline_verdict: Verdict | null;
  openssl_version: string | null;
  commands: CommandOut[];
  exit_code: number | null;
  output: string;
  output_truncated: boolean;
  duration_ms: number;
  sandboxed: boolean;
  manual: boolean;
  signature_forms: string[];
  checks: Record<string, unknown>[];
  details: Record<string, unknown>;
  error: string | null;
  started_at: string;
  finished_at: string;
}

export interface AttachmentOut {
  sha256: string;
  size: number;
  content_type: string;
  created_at: string;
}

export interface RunDetailOut extends RunOut {
  manifest: ManifestOut | null;
  attachment: AttachmentOut | null;
}

export interface MutationCreated {
  mutation: MutationOut;
  runs: RunOut[];
}

export interface ManualResultIn {
  verdict: Verdict;
  tool_version: string;
  note?: string;
  evidence_upload_id?: number | null;
}

// --- run sets, matrix, sharing, demo -----------------------------------------

export interface SourceIn {
  signature_form: SignatureForm;
  container_id: number;
}

export interface RunSetCreate {
  name: string;
  sources: SourceIn[];
  profiles?: ProfileOut[] | null;
  mutations?: MutationId[] | null;
  verifiers: string[];
}

export interface PlanSourceOut {
  signature_form: SignatureForm;
  container_id: number;
  digest: string;
}

export interface PlanVerifierOut {
  key: string;
  version: string;
  mode: AdapterMode;
  in_service?: boolean;
}

export interface SkippedOut {
  profile: ProfileOut;
  mutation: MutationId;
  reason: string;
}

export interface PlanOut {
  sources: PlanSourceOut[];
  profiles: ProfileOut[];
  mutations: MutationId[];
  verifiers: PlanVerifierOut[];
  skipped: SkippedOut[];
}

export interface RunSetOut {
  id: number;
  name: string;
  is_demo: boolean;
  created_at: string;
  plan: PlanOut;
  run_count: number;
  status_counts: Partial<Record<RunStatus, number>>;
}

export interface RunSetPage {
  items: RunSetOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface MatrixColumnOut {
  key: string;
  display_name: string;
  version?: string | null;
}

export interface MatrixCellOut {
  mutation: MutationId;
  verifier: string;
  source_digest?: string;
  status?: RunStatus | null;
  imported?: boolean;
  run_id: number | null;
  result: Result | null;
  baseline_verdict: Verdict | null;
  manual: boolean;
  capability_confirmed: boolean;
  finished_at: string | null;
}

export interface ColumnSummaryOut {
  verifier: string;
  baseline_verdict: Verdict | null;
  counts: boolean;
  detected: number;
  missed: number;
  errors: number;
  not_supported: number;
  supported: number;
}

export interface RowSummaryOut {
  mutation: MutationId;
  detected: number;
  supported: number;
}

export interface MatrixOut {
  run_set_id: number;
  profile: ProfileOut;
  source_digest: string | null;
  rows: MutationId[];
  columns: MatrixColumnOut[];
  cells: MatrixCellOut[];
  column_summaries: ColumnSummaryOut[];
  row_summaries: RowSummaryOut[];
  detected_total: number;
  supported_total: number;
}

export interface ShareLinkOut {
  id: number;
  run_set_id: number;
  allow_rerun: boolean;
  active: boolean;
  created_at: string;
  revoked_at: string | null;
}

export interface ShareLinkCreated extends ShareLinkOut {
  token: string;
}

export interface ShareLinksOut {
  links: ShareLinkOut[];
}

export interface SharedRunSetOut {
  read_only: true;
  allow_rerun: boolean;
  run_set: RunSetOut;
}

export interface DemoRunSetOut {
  demonstration: true;
  read_only: true;
  notice: string;
  run_set: RunSetOut;
}

export interface BatchOut {
  executed: number;
  deferred_busy: number;
  skipped: number;
  recovered: number;
  failed_after_cut_off: number;
  stopped_by_budget: boolean;
  duration_ms: number;
  queued_remaining: number;
}

export interface RunSetProcessOut {
  batch: BatchOut;
  run_set: RunSetOut;
}

export interface ImportPlanItemOut {
  run_id: number;
  verifier: string;
  verifier_version: string;
  profile: ProfileOut;
  recipe: Record<string, unknown>;
  source_digest: string;
  mutated_digest: string;
}

export interface ImportPlanOut {
  run_set_id: number;
  items: ImportPlanItemOut[];
}

export interface ImportOut {
  run_set_id: number;
  imported: RunOut[];
}

// --- admin -------------------------------------------------------------------

export interface QueueCountOut {
  queue: string;
  status: string;
  count: number;
}

export interface FailedJobOut {
  job_id: number;
  queue: string;
  task_name: string;
  run_id: number | null;
  attempts: number;
  failed_at: string | null;
}

export interface QueueStatusOut {
  jobs: QueueCountOut[];
  live_workers: number;
  oldest_waiting_at: string | null;
  run_statuses: Partial<Record<RunStatus, number>>;
  failures: FailedJobOut[];
}

export interface OpenSSLHealthOut {
  available: boolean;
  version: string | null;
  detail: string;
}

export interface AdapterHealthOut {
  key: string;
  display_name: string;
  version: string;
  mode: AdapterMode;
  runs_in_service: boolean;
  healthy: boolean;
  detail: string;
  capability_confirmed: boolean;
  capability_source: string;
  protections: Record<string, Support>;
}

export interface CapabilityTableOut {
  verifier: string;
  display_name: string;
  version: string;
  mode: AdapterMode;
  confirmed: boolean;
  source: string;
  has_adapter: boolean;
  protections: Record<string, Support>;
}

export interface VerifierHealthOut {
  openssl: OpenSSLHealthOut;
  adapters: AdapterHealthOut[];
  capability_tables: CapabilityTableOut[];
}

export interface AdminUserOut {
  user: UserOut;
  usage: UsageOut;
  deletion_pending: boolean;
}

export interface AdminUserPage {
  items: AdminUserOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface AuditEventOut {
  id: number;
  actor_id: number | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface AuditPage {
  items: AuditEventOut[];
  total: number;
  limit: number;
  offset: number;
}

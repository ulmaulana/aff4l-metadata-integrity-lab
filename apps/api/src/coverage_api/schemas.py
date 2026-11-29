"""Request and response models; these define the OpenAPI schema the web app uses."""

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from coverage_core.capability import AdapterMode
from coverage_core.inspector import MemberRole
from coverage_core.results import Result, Support, Verdict
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_core.verifier import CheckKind, Outcome
from coverage_db.enums import ContainerOrigin, MutationId, RunStatus

REAL_EVIDENCE_NOTICE = (
    "Do not upload real case evidence. Containers here are test material for "
    "measuring verifier coverage; uploads are deleted after 14 days."
)
DEMO_NOTICE = (
    "Demonstration data: this run set was built from the bundled sample files. "
    "It is read-only and shows how a coverage matrix is produced."
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- common ---------------------------------------------------------------------------------


class ProfileOut(Model):
    hash_algorithm: HashAlgorithm
    signature_form: SignatureForm


class ProfileIn(Model):
    hash_algorithm: HashAlgorithm
    signature_form: SignatureForm


class HealthOut(Model):
    status: Literal["ok"]
    database: Literal["reachable"]
    version: str


class MessageOut(Model):
    message: str


# --- accounts -------------------------------------------------------------------------------


class RegisterIn(Model):
    """A new account. The rules are checked by the route, which answers with stable codes."""

    username: str
    """3 to 32 characters from a-z, 0-9, `_` and `-`, starting with a letter or digit;
    compared case-insensitively and stored lower-case."""
    password: SecretStr
    """10 to 128 characters after NFKC normalization; not the username."""
    display_name: str | None = None
    """Up to 64 characters; the username when left out or blank."""


class SignInIn(Model):
    username: str
    password: SecretStr


class PasswordChangeIn(Model):
    current_password: SecretStr
    new_password: SecretStr
    """10 to 128 characters after NFKC normalization; not the username."""


class PasswordChangeOut(Model):
    changed: Literal[True]
    other_sessions_ended: int


class UserOut(Model):
    id: int
    username: str
    display_name: str
    is_admin: bool
    suspended: bool
    created_at: dt.datetime


class MeOut(Model):
    signed_in: bool
    user: UserOut | None


class UsageOut(Model):
    storage_bytes: int
    """Container and attachment files stored for the account."""
    storage_reserved_bytes: int
    """Held for signed upload URLs that have not expired (each may still store its
    `max_bytes`); counted against `storage_bytes_limit` together with `storage_bytes`."""
    storage_bytes_limit: int
    runs_today: int
    runs_per_day_limit: int
    queued_jobs: int
    queued_jobs_limit: int
    pending_runs: int


class AccountOut(Model):
    user: UserOut
    usage: UsageOut


class AccountExportOut(Model):
    generated_at: dt.datetime
    notice: str
    data: dict[str, Any]


class SignOutOut(Model):
    signed_out: bool
    sessions_ended: int


class DeletionOut(Model):
    scheduled: bool
    message: str


# --- reference data -------------------------------------------------------------------------


class CatalogEntryOut(Model):
    id: MutationId
    title: str
    elements: list[str]
    edits_value: bool
    baseline: bool
    covering: list[str]


class CatalogOut(Model):
    profile: ProfileOut
    entries: list[CatalogEntryOut]


class VerifierOut(Model):
    key: str
    display_name: str
    version: str
    mode: AdapterMode
    runs_in_service: bool
    """False for manual verifiers and for automated ones whose runs are imported."""
    capability_confirmed: bool
    capability_source: str
    protections: dict[str, Support]


class VerifiersOut(Model):
    verifiers: list[VerifierOut]


class SampleFileOut(Model):
    name: str
    size: int
    sha256: str


class SamplesOut(Model):
    files: list[SampleFileOut]


# --- containers -----------------------------------------------------------------------------


class BuildSummaryOut(Model):
    volume_arn: str
    digest: str
    seed: str
    created: str
    hash_algorithms: list[HashAlgorithm]
    secondary: bool
    signature_form: SignatureForm | None
    signer_generated: bool
    tool: str


class ContainerOut(Model):
    id: int
    display_name: str
    digest: str
    size: int
    origin: ContainerOrigin
    signature_form: SignatureForm | None
    build_summary: BuildSummaryOut | None
    created_at: dt.datetime
    expires_at: dt.datetime | None


class ContainerPage(Model):
    items: list[ContainerOut]
    total: int
    limit: int
    offset: int


class MemberOut(Model):
    name: str
    role: MemberRole
    size: int
    compressed: bool
    sha256: str
    turtle: bool


class InspectionOut(Model):
    digest: str
    digest_bits: list[int]
    size: int
    volume_arn: str | None
    members: list[MemberOut]


class CheckOut(Model):
    kind: CheckKind
    member: str
    outcome: Outcome
    label: str
    detail: str
    algorithm: str | None
    recorded: str | None
    computed: str | None
    signature_form: SignatureForm | None


class VerificationOut(Model):
    valid: bool
    verifier: str
    verifier_version: str
    spec_revision: str
    volume_arn: str | None
    signature_forms: list[SignatureForm]
    checks: list[CheckOut]
    notes: list[str]
    verified_at: dt.datetime
    openssl_version: str | None


class TurtleSourceOut(Model):
    member: str
    role: MemberRole
    text: str
    line_count: int


class InspectorOut(Model):
    notice: str
    container: ContainerOut
    inspection: InspectionOut
    verification: VerificationOut
    sources: list[TurtleSourceOut]


class FieldOut(Model):
    index: int
    line: int
    column: int
    subject: str | None
    predicate: str
    value: str
    datatype: str | None
    language: str | None
    kind: str


class FieldsOut(Model):
    member: str
    fields: list[FieldOut]


class ApplicabilityItemOut(Model):
    mutation: MutationId
    applicable: bool
    reason: str | None


class ApplicabilityOut(Model):
    profile: ProfileOut
    items: list[ApplicabilityItemOut]


# --- mutations and runs ---------------------------------------------------------------------


class MutationCreate(Model):
    source_container_id: int
    mutation: MutationId
    hash_algorithm: HashAlgorithm
    signature_form: SignatureForm
    member: str | None = Field(default=None, max_length=512)
    field_index: int | None = Field(default=None, ge=0)
    new_value: str | None = Field(default=None, max_length=4096)
    algorithm: HashAlgorithm | None = None
    offset: int | None = Field(default=None, ge=0)
    xor_mask: int | None = Field(default=None, ge=1, le=255)
    verifiers: list[str] = Field(default_factory=list, max_length=10)
    run_set_id: int | None = None


class MutationOut(Model):
    id: int
    catalog_id: MutationId
    title: str
    source_container_id: int
    mutated_container_id: int
    profile: ProfileOut
    recipe: dict[str, Any]
    recipe_digest: str
    changed_members: list[str]
    created_at: dt.datetime


class MutationPage(Model):
    items: list[MutationOut]
    total: int
    limit: int
    offset: int


class MemberChangeOut(Model):
    """One member of the source and the mutated container, compared byte for byte.

    `role` and `turtle` describe the member as coverage_core.inspector sees it
    in the mutated container, or in the source when the mutation removed it.
    """

    name: str
    status: Literal["unchanged", "modified", "added", "removed"]
    role: MemberRole
    turtle: bool
    source_size: int | None
    mutated_size: int | None
    source_sha256: str | None
    mutated_sha256: str | None


class MemberComparisonOut(Model):
    mutation_id: int
    members: list[MemberChangeOut]


class DiffLineOut(Model):
    op: Literal["equal", "removed", "added"]
    source_line: int | None
    mutated_line: int | None
    text: str


class DiffOut(Model):
    mutation_id: int
    member: str
    lines: list[DiffLineOut]


class HashImpactOut(Model):
    member: str
    recorded_in: str
    algorithm: str
    recorded: str
    recomputed: str | None
    match: bool
    recorded_bits: list[int]
    recomputed_bits: list[int] | None
    differing_bits: list[int] | None
    differing_count: int | None


class HashImpactsOut(Model):
    mutation_id: int
    source: list[HashImpactOut]
    mutated: list[HashImpactOut]


class VerifierRefOut(Model):
    key: str
    display_name: str
    version: str
    mode: AdapterMode


class RunOut(Model):
    id: int
    run_set_id: int | None
    mutation_id: int
    catalog_id: MutationId
    verifier: VerifierRefOut
    profile: ProfileOut
    status: RunStatus
    manual: bool
    imported: bool
    sandboxed: bool | None
    """From the manifest; None until the run has one."""
    result: Result | None
    baseline_verdict: Verdict | None
    capability_confirmed: bool
    requested_by_owner: bool
    rerun_of_id: int | None
    created_at: dt.datetime
    queued_at: dt.datetime | None
    started_at: dt.datetime | None
    finished_at: dt.datetime | None


class RunPage(Model):
    items: list[RunOut]
    total: int
    limit: int
    offset: int


class CommandOut(Model):
    argv: list[str]
    exit_code: int | None
    output: str
    output_truncated: bool
    duration_ms: int
    timed_out: bool
    sandboxed: bool


class ManifestOut(Model):
    model_config = ConfigDict(extra="ignore")

    manifest_version: int
    spec_revision: str
    mutation: MutationId
    recipe: dict[str, Any]
    recipe_digest: str
    source_digest: str
    container_digest: str
    verifier: str
    verifier_name: str
    verifier_version: str
    mode: AdapterMode
    profile: ProfileOut
    capability_confirmed: bool
    support: Support | None
    verdict: Verdict
    result: Result | None
    baseline_verdict: Verdict | None
    openssl_version: str | None
    commands: list[CommandOut]
    exit_code: int | None
    output: str
    output_truncated: bool
    duration_ms: int
    sandboxed: bool
    manual: bool
    signature_forms: list[str]
    checks: list[dict[str, Any]]
    details: dict[str, Any]
    error: str | None
    started_at: dt.datetime
    finished_at: dt.datetime


class AttachmentOut(Model):
    sha256: str
    size: int
    content_type: str
    created_at: dt.datetime


class RunDetailOut(RunOut):
    manifest: ManifestOut | None
    attachment: AttachmentOut | None


class MutationCreated(Model):
    mutation: MutationOut
    runs: list[RunOut]


# --- run sets, matrix, sharing ---------------------------------------------------------------


class SourceIn(Model):
    signature_form: SignatureForm
    container_id: int


class RunSetCreate(Model):
    name: str = Field(min_length=1, max_length=120)
    sources: list[SourceIn] = Field(min_length=1, max_length=2)
    profiles: list[ProfileIn] | None = Field(default=None, max_length=4)
    mutations: list[MutationId] | None = Field(default=None, max_length=12)
    verifiers: list[str] = Field(min_length=1, max_length=10)


class PlanSourceOut(Model):
    signature_form: SignatureForm
    container_id: int
    digest: str


class PlanVerifierOut(Model):
    key: str
    version: str
    mode: AdapterMode
    in_service: bool = False


class SkippedOut(Model):
    profile: ProfileOut
    mutation: MutationId
    reason: str


class PlanOut(Model):
    sources: list[PlanSourceOut]
    profiles: list[ProfileOut]
    mutations: list[MutationId]
    verifiers: list[PlanVerifierOut]
    skipped: list[SkippedOut]


class RunSetOut(Model):
    id: int
    name: str
    is_demo: bool
    created_at: dt.datetime
    plan: PlanOut
    run_count: int
    status_counts: dict[RunStatus, int]


class RunSetPage(Model):
    items: list[RunSetOut]
    total: int
    limit: int
    offset: int


class MatrixColumnOut(Model):
    key: str
    display_name: str
    version: str | None


class MatrixCellOut(Model):
    mutation: MutationId
    verifier: str
    status: RunStatus | None
    """Status of the cell's run; None when the cell has no run."""
    source_digest: str
    imported: bool
    run_id: int | None
    result: Result | None
    baseline_verdict: Verdict | None
    manual: bool
    capability_confirmed: bool
    finished_at: dt.datetime | None


class ColumnSummaryOut(Model):
    verifier: str
    baseline_verdict: Verdict | None
    counts: bool
    detected: int
    missed: int
    errors: int
    not_supported: int
    supported: int


class RowSummaryOut(Model):
    mutation: MutationId
    detected: int
    supported: int


class MatrixOut(Model):
    run_set_id: int
    profile: ProfileOut
    source_digest: str | None
    rows: list[MutationId]
    columns: list[MatrixColumnOut]
    cells: list[MatrixCellOut]
    column_summaries: list[ColumnSummaryOut]
    row_summaries: list[RowSummaryOut]
    detected_total: int
    supported_total: int


class ShareLinkCreate(Model):
    allow_rerun: bool = False


class ShareLinkOut(Model):
    id: int
    run_set_id: int
    allow_rerun: bool
    active: bool
    created_at: dt.datetime
    revoked_at: dt.datetime | None


class ShareLinkCreated(ShareLinkOut):
    token: str


class ShareLinksOut(Model):
    links: list[ShareLinkOut]


class SharedRunSetOut(Model):
    read_only: Literal[True]
    allow_rerun: bool
    run_set: RunSetOut


class DemoRunSetOut(Model):
    demonstration: Literal[True]
    read_only: Literal[True]
    notice: str
    run_set: RunSetOut


# --- admin ----------------------------------------------------------------------------------


class QueueCountOut(Model):
    queue: str
    status: str
    count: int


class FailedJobOut(Model):
    job_id: int
    queue: str
    task_name: str
    run_id: int | None
    attempts: int
    failed_at: dt.datetime | None


class QueueStatusOut(Model):
    jobs: list[QueueCountOut]
    live_workers: int
    oldest_waiting_at: dt.datetime | None
    run_statuses: dict[RunStatus, int]
    failures: list[FailedJobOut]


class AdapterHealthOut(Model):
    key: str
    display_name: str
    version: str
    mode: AdapterMode
    runs_in_service: bool
    healthy: bool
    detail: str
    capability_confirmed: bool
    capability_source: str
    protections: dict[str, Support]


class CapabilityTableOut(Model):
    verifier: str
    display_name: str
    version: str
    mode: AdapterMode
    confirmed: bool
    source: str
    has_adapter: bool
    protections: dict[str, Support]


class OpenSSLHealthOut(Model):
    """Whether `openssl version` works in the environment the api runs in."""

    available: bool
    version: str | None
    detail: str


class VerifierHealthOut(Model):
    openssl: OpenSSLHealthOut
    adapters: list[AdapterHealthOut]
    capability_tables: list[CapabilityTableOut]


class AdminUserOut(Model):
    user: UserOut
    usage: UsageOut
    deletion_pending: bool
    password_set: bool
    """False for an account migrated from OAuth sign-in until the operator resets its
    password (`manage reset-password`); such an account cannot sign in."""


class AdminUserPage(Model):
    items: list[AdminUserOut]
    total: int
    limit: int
    offset: int


class AuditEventOut(Model):
    id: int
    actor_id: int | None
    actor_username: str | None
    """None for events without an actor (maintenance, failed sign-ins) and for removed
    accounts."""
    action: str
    target_type: str | None
    target_id: str | None
    details: dict[str, Any]
    created_at: dt.datetime


class AuditPage(Model):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int


# --- uploads and downloads through signed URLs ------------------------------------------------


class UploadStart(Model):
    """A container the browser is about to upload (the name is for display only)."""

    file_name: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1)


class EvidenceUploadStart(Model):
    """A screenshot or log the browser is about to upload for a manual run."""

    file_name: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1)
    content_type: Literal["image/png", "image/jpeg", "text/plain"]


class UploadTicketOut(Model):
    """Where and how the browser uploads the file: one request, before `expires_at`.

    `upload_url` is an absolute https URL for Supabase Storage, or a relative
    /api/ path for the local storage backend.
    """

    upload_id: int
    upload_url: str
    method: Literal["PUT"]
    headers: dict[str, str]
    max_bytes: int
    expires_at: dt.datetime


class DownloadOut(Model):
    """A short-lived URL for one download (absolute for Supabase, a relative /api/ path locally)."""

    url: str
    method: Literal["GET"]
    file_name: str
    expires_at: dt.datetime


class ManualResultIn(Model):
    verdict: Verdict
    tool_version: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=4000)
    evidence_upload_id: int | None = None


# --- queue processing, maintenance, imports ------------------------------------------------------


class BatchOut(Model):
    executed: int
    deferred_busy: int
    skipped: int
    recovered: int
    failed_after_cut_off: int
    stopped_by_budget: bool
    duration_ms: int
    queued_remaining: int


class RunSetProcessOut(Model):
    busy: bool
    """Another batch of this run set was running, so none was started (HTTP 202)."""
    batch: BatchOut
    run_set: RunSetOut


class RunsProcessOut(Model):
    busy: bool
    """Another batch of this account's standalone runs was running (HTTP 202)."""
    batch: BatchOut


class MaintenanceOut(Model):
    expired_containers: int
    deleted_accounts: int
    expired_sessions: int
    expired_uploads: int
    orphan_objects: int


class ImportIn(Model):
    """Manifests written by `coverage-lab` (RunManifest dicts), at most 4 MB in all."""

    manifests: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class ImportOut(Model):
    run_set_id: int
    imported: list[RunOut]


class ImportPlanItemOut(Model):
    run_id: int
    verifier: str
    verifier_version: str
    profile: ProfileOut
    recipe: dict[str, Any]
    source_digest: str
    mutated_digest: str


class ImportPlanOut(Model):
    run_set_id: int
    items: list[ImportPlanItemOut]

"""Enumerations stored in the database.

Domain enumerations are the coverage_core ones themselves, so the stored values
always mirror core: Result, Verdict, HashAlgorithm, SignatureForm, MutationId
and AdapterMode. The others belong to accounts, storage and the job flow.
"""

from enum import StrEnum

from coverage_core.capability import AdapterMode
from coverage_core.mutations import MutationId
from coverage_core.results import Result, Verdict
from coverage_core.spec import HashAlgorithm, SignatureForm


class OAuthProvider(StrEnum):
    GITHUB = "github"
    GOOGLE = "google"
    LOCAL = "local"
    SYSTEM = "system"
    """The built-in account that owns the public demonstration run set."""


class Role(StrEnum):
    USER = "user"
    ADMIN = "admin"


class ContainerOrigin(StrEnum):
    BUILT = "built"
    UPLOADED = "uploaded"
    MUTATED = "mutated"


class RunStatus(StrEnum):
    PENDING = "pending"
    """Created; waiting for one of the requester's queue slots (PRD section 9)."""
    QUEUED = "queued"
    """Deferred to the job queue."""
    RUNNING = "running"
    FINISHED = "finished"
    AWAITING_MANUAL = "awaiting_manual"
    """A manual verifier run waiting for its recorded result."""
    AWAITING_IMPORT = "awaiting_import"
    """An automated verifier that does not run in the service (aff4-forensic): its
    manifest is made by the CLI elsewhere and imported (ADR 0006)."""


class UploadPurpose(StrEnum):
    CONTAINER = "container"
    EVIDENCE = "evidence"


class AuditAction(StrEnum):
    REGISTER = "register"
    SIGN_IN = "sign_in"
    SIGN_OUT = "sign_out"
    SIGN_OUT_EVERYWHERE = "sign_out_everywhere"
    PASSWORD_CHANGE = "password_change"  # noqa: S105  # audit action name
    UPLOAD = "upload"
    BUILD = "build"
    MUTATION = "mutation"
    RUN = "run"
    RERUN = "rerun"
    MANUAL_RESULT = "manual_result"
    RUN_SET = "run_set"
    SHARE_CREATE = "share_create"
    SHARE_REVOKE = "share_revoke"
    EXPORT = "export"
    ACCOUNT_EXPORT = "account_export"
    CONTAINER_DELETE = "container_delete"
    RUN_SET_DELETE = "run_set_delete"
    ACCOUNT_DELETE = "account_delete"
    ADMIN_SUSPEND = "admin_suspend"
    ADMIN_UNSUSPEND = "admin_unsuspend"
    ADMIN_DELETE = "admin_delete"
    ADMIN_PASSWORD_RESET = "admin_password_reset"  # noqa: S105  # audit action name
    ADMIN_ROLE_CHANGE = "admin_role_change"
    PURGE = "purge"
    IMPORT = "import"
    PROCESS = "process"


__all__ = [
    "AdapterMode",
    "AuditAction",
    "ContainerOrigin",
    "HashAlgorithm",
    "MutationId",
    "OAuthProvider",
    "Result",
    "Role",
    "RunStatus",
    "SignatureForm",
    "UploadPurpose",
    "Verdict",
]

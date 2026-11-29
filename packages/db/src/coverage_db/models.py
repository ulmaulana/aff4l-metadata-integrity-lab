"""SQLModel tables (PRD section 7, data model).

Every user-owned table carries an indexed `owner_id`. Personal data is limited
to the username and display name on `user` (PRD section 8).
Enumerations are stored as their string values with a CHECK constraint, not as
native PostgreSQL enums, so adding a value is a constraint change only.

Primary keys are typed `int` and are None only between construction and the
first flush; repository functions always flush before returning a new row.
"""

import datetime as dt
from enum import StrEnum
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel
from sqlmodel.sql.sqltypes import UTCDateTime

from coverage_db.credentials import USERNAME_MAX, USERNAME_SQL_PATTERN
from coverage_db.enums import (
    AdapterMode,
    ContainerOrigin,
    HashAlgorithm,
    MutationId,
    Result,
    RunStatus,
    SignatureForm,
    UploadPurpose,
    Verdict,
)

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
SQLModel.metadata.naming_convention = NAMING_CONVENTION

ENUM_LENGTH = 32
DIGEST_LENGTH = 64
TOKEN_HASH_LENGTH = 64
PASSWORD_HASH_LENGTH = 255


def autogenerate_includes(name: str | None, type_: str, parent_names: object) -> bool:
    """Alembic autogenerate filter: Procrastinate's tables are managed by its own SQL."""
    return not (type_ == "table" and name is not None and name.startswith("procrastinate_"))


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _values(enum_class: type[StrEnum]) -> list[str]:
    return [member.value for member in enum_class]


def enum_column(enum_class: type[StrEnum], name: str) -> sa.Enum:
    """A VARCHAR column holding the enum's values, checked by a named constraint."""
    return sa.Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=ENUM_LENGTH,
        values_callable=_values,
        validate_strings=True,
    )


def _timestamp() -> UTCDateTime:
    return UTCDateTime()


class User(SQLModel, table=True):
    """An account. Only the username and display name are personal data.

    The username is stored lower-case (coverage_db.credentials). The password
    is stored only as an Argon2id PHC string; it is NULL for the system account
    and, until the operator sets one, for an account migrated from OAuth sign-in
    (migration 0004), so neither can sign in. The system account (`is_system`)
    owns the public demonstration run set. `is_admin` is set only with
    `python -m coverage_api.manage set-admin`.
    """

    __tablename__ = "user"
    __table_args__ = (
        sa.CheckConstraint(f"username ~ '{USERNAME_SQL_PATTERN}'", name="username_format"),
        sa.CheckConstraint(
            "NOT is_system OR password_hash IS NULL", name="system_without_password"
        ),
    )

    id: int = Field(default=None, primary_key=True)
    username: str = Field(max_length=USERNAME_MAX, unique=True)
    display_name: str = Field(max_length=255)
    password_hash: str | None = Field(default=None, max_length=PASSWORD_HASH_LENGTH)
    password_changed_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())
    is_admin: bool = False
    is_system: bool = False
    suspended_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())
    deleted_at: dt.datetime | None = Field(default=None, sa_type=_timestamp(), index=True)
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())


class UserSession(SQLModel, table=True):
    """A server-side session. Only the SHA-256 of the cookie token is stored."""

    __tablename__ = "session"

    id: int = Field(default=None, primary_key=True)
    token_hash: str = Field(max_length=TOKEN_HASH_LENGTH, unique=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    csrf_token: str = Field(max_length=64)
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())
    last_seen_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())
    expires_at: dt.datetime = Field(sa_type=_timestamp(), index=True)


class Container(SQLModel, table=True):
    """An evidence container file in the store. Uploads expire after 14 days."""

    __tablename__ = "container"

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    digest: str = Field(max_length=DIGEST_LENGTH, index=True)
    storage_path: str = Field(max_length=255)
    size: int = Field(sa_type=sa.BigInteger())
    origin: ContainerOrigin = Field(sa_type=enum_column(ContainerOrigin, "container_origin"))
    display_name: str = Field(max_length=255)
    build_summary: dict[str, Any] | None = Field(default=None, sa_type=JSONB())
    signature_form: SignatureForm | None = Field(
        default=None, sa_type=enum_column(SignatureForm, "container_signature_form")
    )
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())
    expires_at: dt.datetime | None = Field(default=None, sa_type=_timestamp(), index=True)


class Mutation(SQLModel, table=True):
    """One mutation of one source container, stored as a replayable recipe."""

    __tablename__ = "mutation"

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    source_container_id: int = Field(foreign_key="container.id", ondelete="CASCADE", index=True)
    mutated_container_id: int = Field(foreign_key="container.id", ondelete="CASCADE", index=True)
    catalog_id: MutationId = Field(sa_type=enum_column(MutationId, "mutation_catalog_id"))
    hash_algorithm: HashAlgorithm = Field(
        sa_type=enum_column(HashAlgorithm, "mutation_hash_algorithm")
    )
    signature_form: SignatureForm = Field(
        sa_type=enum_column(SignatureForm, "mutation_signature_form")
    )
    recipe: dict[str, Any] = Field(sa_type=JSONB())
    recipe_digest: str = Field(max_length=DIGEST_LENGTH, index=True)
    changed_members: list[str] = Field(default_factory=list, sa_type=JSONB())
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())


class Verifier(SQLModel, table=True):
    """A verifier version the lab has run, with its capability table at that time."""

    __tablename__ = "verifier"
    __table_args__ = (sa.UniqueConstraint("key", "version"),)

    id: int = Field(default=None, primary_key=True)
    key: str = Field(max_length=64)
    display_name: str = Field(max_length=255)
    version: str = Field(max_length=64)
    mode: AdapterMode = Field(sa_type=enum_column(AdapterMode, "verifier_mode"))
    capability_table: dict[str, Any] = Field(sa_type=JSONB())
    confirmed: bool = False
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())
    updated_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())


class RunSet(SQLModel, table=True):
    """A named group of runs that produces one coverage matrix per profile."""

    __tablename__ = "run_set"

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    name: str = Field(max_length=255)
    is_demo: bool = Field(default=False, index=True)
    plan: dict[str, Any] = Field(default_factory=dict, sa_type=JSONB())
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())


class Run(SQLModel, table=True):
    """One verifier executed once on one mutated container (PRD F7).

    `owner_id` owns the data (the run set or mutation owner). `requested_by_id`
    started the run; quotas count against it. They differ only for a re-run an
    examiner starts from a shared run set (`share_link_id` names the link): such
    a run is shown with the run set but never becomes a matrix cell, and each
    link allows one re-run of a run.
    """

    __tablename__ = "run"
    __table_args__ = (
        sa.Index("ix_run_requested_by_id_created_at", "requested_by_id", "created_at"),
        sa.Index("ix_run_requested_by_id_status", "requested_by_id", "status"),
        sa.Index(
            "uq_run_rerun_of_id_share_link_id",
            "rerun_of_id",
            "share_link_id",
            unique=True,
            postgresql_where=sa.text("share_link_id IS NOT NULL"),
        ),
    )

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    run_set_id: int | None = Field(
        default=None, foreign_key="run_set.id", ondelete="CASCADE", index=True
    )
    mutation_id: int = Field(foreign_key="mutation.id", ondelete="CASCADE", index=True)
    verifier_id: int = Field(foreign_key="verifier.id", ondelete="RESTRICT", index=True)
    catalog_id: MutationId = Field(sa_type=enum_column(MutationId, "run_catalog_id"))
    hash_algorithm: HashAlgorithm = Field(sa_type=enum_column(HashAlgorithm, "run_hash_algorithm"))
    signature_form: SignatureForm = Field(sa_type=enum_column(SignatureForm, "run_signature_form"))
    status: RunStatus = Field(sa_type=enum_column(RunStatus, "run_status"), index=True)
    manual: bool = False
    imported: bool = False
    """The manifest was produced outside the service and imported (ADR 0006)."""
    attempts: int = 0
    """Times a batch started executing this run (a cut-off run is retried once)."""
    manifest: dict[str, Any] | None = Field(default=None, sa_type=JSONB())
    result: Result | None = Field(default=None, sa_type=enum_column(Result, "run_result"))
    baseline_verdict: Verdict | None = Field(
        default=None, sa_type=enum_column(Verdict, "run_baseline_verdict")
    )
    requested_by_id: int | None = Field(default=None, foreign_key="user.id", ondelete="SET NULL")
    rerun_of_id: int | None = Field(
        default=None, foreign_key="run.id", ondelete="SET NULL", index=True
    )
    share_link_id: int | None = Field(
        default=None, foreign_key="share_link.id", ondelete="SET NULL", index=True
    )
    """The share link an examiner's re-run was started through."""
    job_id: int | None = Field(default=None, sa_type=sa.BigInteger())
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp(), index=True)
    queued_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())
    started_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())
    finished_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())


class RunAttachment(SQLModel, table=True):
    """The screenshot or log recorded with a manual run, stored as a file with its SHA-256."""

    __tablename__ = "run_attachment"

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    run_id: int = Field(foreign_key="run.id", ondelete="CASCADE", unique=True)
    storage_path: str = Field(max_length=255)
    sha256: str = Field(max_length=DIGEST_LENGTH)
    size: int = Field(sa_type=sa.BigInteger())
    content_type: str = Field(max_length=32)
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())


class PendingUpload(SQLModel, table=True):
    """A signed upload URL issued for one object, kept until the URL expires.

    The row outlives completion (`completed_at`): the signed URL stays usable
    until `expires_at`, so its key is kept out of the orphan sweep and its
    `max_bytes` stays reserved against the storage quota until maintenance
    removes the row and whatever object is under the key.
    """

    __tablename__ = "pending_upload"

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    purpose: UploadPurpose = Field(sa_type=enum_column(UploadPurpose, "upload_purpose"))
    object_key: str = Field(max_length=255, unique=True)
    max_bytes: int = Field(sa_type=sa.BigInteger())
    content_type: str = Field(max_length=64)
    display_name: str | None = Field(default=None, max_length=255)
    run_id: int | None = Field(default=None, foreign_key="run.id", ondelete="CASCADE", index=True)
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())
    expires_at: dt.datetime = Field(sa_type=_timestamp(), index=True)
    completed_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())


class RateLimitWindow(SQLModel, table=True):
    """One counter in one fixed window (coverage_db.rate_limit): requests per client
    address and minute (PRD section 9), sign-in failures and registrations (ADR 0007).

    What is counted is stored only as a keyed hash, and maintenance removes rows
    once the longest window (one hour) has ended.
    """

    __tablename__ = "rate_limit_window"

    key_hash: str = Field(max_length=64, primary_key=True)
    window_start: dt.datetime = Field(sa_type=_timestamp(), primary_key=True, index=True)
    count: int = 0


class ShareLink(SQLModel, table=True):
    """Read-only access to one run set by a token; only the token's SHA-256 is stored."""

    __tablename__ = "share_link"

    id: int = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    run_set_id: int = Field(foreign_key="run_set.id", ondelete="CASCADE", index=True)
    token_hash: str = Field(max_length=TOKEN_HASH_LENGTH, unique=True)
    allow_rerun: bool = False
    revoked_at: dt.datetime | None = Field(default=None, sa_type=_timestamp())
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp())


class AuditEvent(SQLModel, table=True):
    """Sign-in, upload, run, share, export and delete events. Details hold no personal data."""

    __tablename__ = "audit_event"

    id: int = Field(default=None, primary_key=True)
    actor_id: int | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL", index=True
    )
    action: str = Field(max_length=64, index=True)
    target_type: str | None = Field(default=None, max_length=32)
    target_id: str | None = Field(default=None, max_length=64)
    details: dict[str, Any] = Field(default_factory=dict, sa_type=JSONB())
    created_at: dt.datetime = Field(default_factory=utcnow, sa_type=_timestamp(), index=True)


USER_OWNED_TABLES = (
    Container,
    Mutation,
    RunSet,
    Run,
    RunAttachment,
    PendingUpload,
    ShareLink,
)
"""Tables whose rows belong to one user through `owner_id`."""

ALL_TABLES = (
    User,
    UserSession,
    Container,
    Mutation,
    Verifier,
    RunSet,
    Run,
    RunAttachment,
    PendingUpload,
    RateLimitWindow,
    ShareLink,
    AuditEvent,
)

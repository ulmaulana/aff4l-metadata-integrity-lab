"""Initial schema: application tables and the Procrastinate 3.12 job queue.

The Procrastinate schema is Procrastinate's own `schema.sql` for the installed
version (3.12), read through `procrastinate.schema.SchemaManager`, never a
hand-written copy. Later Procrastinate releases are applied as new revisions
that run the matching files from `procrastinate.sql.migrations` with
`procrastinate.contrib.alembic.migrations_utils.run_procrastinate_sql`.

Revision ID: 0001
Revises:
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from procrastinate.contrib.alembic import migrations_utils
from procrastinate.schema import SchemaManager
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROVIDERS = ("github", "google", "system")
ROLES = ("user", "admin")
ORIGINS = ("built", "uploaded", "mutated")
SIGNATURE_FORMS = ("cms", "raw")
HASH_ALGORITHMS = ("sha256", "sha512")
MUTATIONS = tuple(f"M{number}" for number in range(1, 13))
MODES = ("automated", "manual")
RUN_STATUSES = ("pending", "queued", "running", "finished", "awaiting_manual")
RESULTS = ("detected", "missed", "error", "not_supported")
VERDICTS = ("valid", "invalid", "error")


def _timestamp(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _string(name: str, length: int, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.String(length), nullable=nullable)


def _enum(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.String(32), nullable=nullable)


def _check_in(
    table: str, column: str, values: Sequence[str], constraint: str
) -> sa.CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return sa.CheckConstraint(f"{column} IN ({allowed})", name=op.f(f"ck_{table}_{constraint}"))


def _jsonb(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=nullable)


def _owner(table: str) -> tuple[sa.Column[object], sa.ForeignKeyConstraint]:
    return (
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["user.id"], name=op.f(f"fk_{table}_owner_id_user"), ondelete="CASCADE"
        ),
    )


def _index(table: str, *columns: str, name: str | None = None) -> None:
    index_name = name or op.f(f"ix_{table}_{'_'.join(columns)}")
    op.create_index(index_name, table, list(columns), unique=False)


def _install_procrastinate() -> None:
    schema_sql = SchemaManager.get_schema()
    context = op.get_context()
    if context.as_sql:
        context.impl.static_output(schema_sql)
    else:
        migrations_utils.execute_script(schema_sql)


def upgrade() -> None:
    _install_procrastinate()

    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), nullable=False),
        _enum("provider"),
        _string("subject", 255),
        _string("display_name", 255),
        _string("email", 320, nullable=True),
        _enum("role"),
        _timestamp("suspended_at", nullable=True),
        _timestamp("deleted_at", nullable=True),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user")),
        sa.UniqueConstraint("provider", "subject", name=op.f("uq_user_provider_subject")),
        _check_in("user", "provider", PROVIDERS, "oauth_provider"),
        _check_in("user", "role", ROLES, "user_role"),
    )
    _index("user", "deleted_at")

    op.create_table(
        "session",
        sa.Column("id", sa.Integer(), nullable=False),
        _string("token_hash", 64),
        sa.Column("user_id", sa.Integer(), nullable=False),
        _string("csrf_token", 64),
        _timestamp("created_at"),
        _timestamp("last_seen_at"),
        _timestamp("expires_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_session_token_hash")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_session_user_id_user"), ondelete="CASCADE"
        ),
    )
    _index("session", "user_id")
    _index("session", "expires_at")

    op.create_table(
        "oauth_state",
        sa.Column("id", sa.Integer(), nullable=False),
        _string("state_hash", 64),
        _enum("provider"),
        _string("code_verifier", 128),
        _string("nonce", 64),
        _string("next_path", 512),
        _timestamp("created_at"),
        _timestamp("expires_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_state")),
        sa.UniqueConstraint("state_hash", name=op.f("uq_oauth_state_state_hash")),
        _check_in("oauth_state", "provider", PROVIDERS, "oauth_state_provider"),
    )
    _index("oauth_state", "expires_at")

    op.create_table(
        "verifier",
        sa.Column("id", sa.Integer(), nullable=False),
        _string("key", 64),
        _string("display_name", 255),
        _string("version", 64),
        _enum("mode"),
        _jsonb("capability_table"),
        sa.Column("confirmed", sa.Boolean(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_verifier")),
        sa.UniqueConstraint("key", "version", name=op.f("uq_verifier_key_version")),
        _check_in("verifier", "mode", MODES, "verifier_mode"),
    )

    op.create_table(
        "audit_event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        _string("action", 64),
        _string("target_type", 32, nullable=True),
        _string("target_id", 64, nullable=True),
        _jsonb("details"),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_event")),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["user.id"],
            name=op.f("fk_audit_event_actor_id_user"),
            ondelete="SET NULL",
        ),
    )
    _index("audit_event", "actor_id")
    _index("audit_event", "action")
    _index("audit_event", "created_at")

    owner_column, owner_key = _owner("container")
    op.create_table(
        "container",
        sa.Column("id", sa.Integer(), nullable=False),
        owner_column,
        _string("digest", 64),
        _string("storage_path", 255),
        sa.Column("size", sa.BigInteger(), nullable=False),
        _enum("origin"),
        _string("display_name", 255),
        _jsonb("build_summary", nullable=True),
        _enum("signature_form", nullable=True),
        _timestamp("created_at"),
        _timestamp("expires_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_container")),
        owner_key,
        _check_in("container", "origin", ORIGINS, "container_origin"),
        _check_in("container", "signature_form", SIGNATURE_FORMS, "container_signature_form"),
    )
    _index("container", "owner_id")
    _index("container", "digest")
    _index("container", "expires_at")

    owner_column, owner_key = _owner("mutation")
    op.create_table(
        "mutation",
        sa.Column("id", sa.Integer(), nullable=False),
        owner_column,
        sa.Column("source_container_id", sa.Integer(), nullable=False),
        sa.Column("mutated_container_id", sa.Integer(), nullable=False),
        _enum("catalog_id"),
        _enum("hash_algorithm"),
        _enum("signature_form"),
        _jsonb("recipe"),
        _string("recipe_digest", 64),
        _jsonb("changed_members"),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mutation")),
        owner_key,
        sa.ForeignKeyConstraint(
            ["source_container_id"],
            ["container.id"],
            name=op.f("fk_mutation_source_container_id_container"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["mutated_container_id"],
            ["container.id"],
            name=op.f("fk_mutation_mutated_container_id_container"),
            ondelete="CASCADE",
        ),
        _check_in("mutation", "catalog_id", MUTATIONS, "mutation_catalog_id"),
        _check_in("mutation", "hash_algorithm", HASH_ALGORITHMS, "mutation_hash_algorithm"),
        _check_in("mutation", "signature_form", SIGNATURE_FORMS, "mutation_signature_form"),
    )
    _index("mutation", "owner_id")
    _index("mutation", "source_container_id")
    _index("mutation", "mutated_container_id")
    _index("mutation", "recipe_digest")

    owner_column, owner_key = _owner("run_set")
    op.create_table(
        "run_set",
        sa.Column("id", sa.Integer(), nullable=False),
        owner_column,
        _string("name", 255),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        _jsonb("plan"),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_set")),
        owner_key,
    )
    _index("run_set", "owner_id")
    _index("run_set", "is_demo")

    owner_column, owner_key = _owner("run")
    op.create_table(
        "run",
        sa.Column("id", sa.Integer(), nullable=False),
        owner_column,
        sa.Column("run_set_id", sa.Integer(), nullable=True),
        sa.Column("mutation_id", sa.Integer(), nullable=False),
        sa.Column("verifier_id", sa.Integer(), nullable=False),
        _enum("catalog_id"),
        _enum("hash_algorithm"),
        _enum("signature_form"),
        _enum("status"),
        sa.Column("manual", sa.Boolean(), nullable=False),
        _jsonb("manifest", nullable=True),
        _enum("result", nullable=True),
        _enum("baseline_verdict", nullable=True),
        sa.Column("requested_by_id", sa.Integer(), nullable=True),
        sa.Column("rerun_of_id", sa.Integer(), nullable=True),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        _timestamp("created_at"),
        _timestamp("queued_at", nullable=True),
        _timestamp("started_at", nullable=True),
        _timestamp("finished_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run")),
        owner_key,
        sa.ForeignKeyConstraint(
            ["run_set_id"],
            ["run_set.id"],
            name=op.f("fk_run_run_set_id_run_set"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["mutation_id"],
            ["mutation.id"],
            name=op.f("fk_run_mutation_id_mutation"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["verifier_id"],
            ["verifier.id"],
            name=op.f("fk_run_verifier_id_verifier"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["user.id"],
            name=op.f("fk_run_requested_by_id_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["rerun_of_id"], ["run.id"], name=op.f("fk_run_rerun_of_id_run"), ondelete="SET NULL"
        ),
        _check_in("run", "catalog_id", MUTATIONS, "run_catalog_id"),
        _check_in("run", "hash_algorithm", HASH_ALGORITHMS, "run_hash_algorithm"),
        _check_in("run", "signature_form", SIGNATURE_FORMS, "run_signature_form"),
        _check_in("run", "status", RUN_STATUSES, "run_status"),
        _check_in("run", "result", RESULTS, "run_result"),
        _check_in("run", "baseline_verdict", VERDICTS, "run_baseline_verdict"),
    )
    _index("run", "owner_id")
    _index("run", "run_set_id")
    _index("run", "mutation_id")
    _index("run", "verifier_id")
    _index("run", "status")
    _index("run", "rerun_of_id")
    _index("run", "created_at")
    _index("run", "requested_by_id", "created_at", name="ix_run_requested_by_id_created_at")
    _index("run", "requested_by_id", "status", name="ix_run_requested_by_id_status")

    owner_column, owner_key = _owner("run_attachment")
    op.create_table(
        "run_attachment",
        sa.Column("id", sa.Integer(), nullable=False),
        owner_column,
        sa.Column("run_id", sa.Integer(), nullable=False),
        _string("storage_path", 255),
        _string("sha256", 64),
        sa.Column("size", sa.BigInteger(), nullable=False),
        _string("content_type", 32),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_attachment")),
        owner_key,
        sa.ForeignKeyConstraint(
            ["run_id"], ["run.id"], name=op.f("fk_run_attachment_run_id_run"), ondelete="CASCADE"
        ),
        sa.UniqueConstraint("run_id", name=op.f("uq_run_attachment_run_id")),
    )
    _index("run_attachment", "owner_id")

    owner_column, owner_key = _owner("share_link")
    op.create_table(
        "share_link",
        sa.Column("id", sa.Integer(), nullable=False),
        owner_column,
        sa.Column("run_set_id", sa.Integer(), nullable=False),
        _string("token_hash", 64),
        sa.Column("allow_rerun", sa.Boolean(), nullable=False),
        _timestamp("revoked_at", nullable=True),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_share_link")),
        owner_key,
        sa.ForeignKeyConstraint(
            ["run_set_id"],
            ["run_set.id"],
            name=op.f("fk_share_link_run_set_id_run_set"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("token_hash", name=op.f("uq_share_link_token_hash")),
    )
    _index("share_link", "owner_id")
    _index("share_link", "run_set_id")


def downgrade() -> None:
    raise NotImplementedError(
        "The initial schema includes the Procrastinate schema, whose migrations are "
        "irreversible. Restore a database backup instead of downgrading."
    )

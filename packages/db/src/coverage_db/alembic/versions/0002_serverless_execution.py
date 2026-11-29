"""Serverless execution (ADR 0005, ADR 0006): imports, retries, uploads, rate limit.

- `run.imported`: the manifest was made outside the service and imported.
- `run.attempts`: how often a batch started the run (a cut-off run is retried once).
- run status `awaiting_import` for automated verifiers that do not run in the service.
- `pending_upload`: signed upload URLs issued and not yet completed.
- `rate_limit_window`: per-address request counts, one row per minute.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = ("pending", "queued", "running", "finished", "awaiting_manual")
NEW_STATUSES = (*OLD_STATUSES, "awaiting_import")
PURPOSES = ("container", "evidence")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    op.add_column(
        "run", sa.Column("imported", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "run", sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0"))
    )
    op.drop_constraint(op.f("ck_run_run_status"), "run", type_="check")
    op.create_check_constraint(op.f("ck_run_run_status"), "run", _in("status", NEW_STATUSES))

    op.create_table(
        "pending_upload",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("object_key", sa.String(255), nullable=False),
        sa.Column("max_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pending_upload")),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["user.id"],
            name=op.f("fk_pending_upload_owner_id_user"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["run.id"], name=op.f("fk_pending_upload_run_id_run"), ondelete="CASCADE"
        ),
        sa.UniqueConstraint("object_key", name=op.f("uq_pending_upload_object_key")),
        sa.CheckConstraint(_in("purpose", PURPOSES), name=op.f("ck_pending_upload_upload_purpose")),
    )
    op.create_index(op.f("ix_pending_upload_owner_id"), "pending_upload", ["owner_id"])
    op.create_index(op.f("ix_pending_upload_run_id"), "pending_upload", ["run_id"])
    op.create_index(op.f("ix_pending_upload_expires_at"), "pending_upload", ["expires_at"])

    op.create_table(
        "rate_limit_window",
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("key_hash", "window_start", name=op.f("pk_rate_limit_window")),
    )
    op.create_index(
        op.f("ix_rate_limit_window_window_start"), "rate_limit_window", ["window_start"]
    )


def downgrade() -> None:
    waiting = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM run WHERE status = 'awaiting_import'"))
        .scalar_one()
    )
    if waiting:
        raise RuntimeError(
            f"Downgrade to 0001 refused: {waiting} runs wait for an imported manifest "
            "(status awaiting_import), which revision 0001 cannot represent. Import or "
            "delete them first."
        )
    op.drop_table("rate_limit_window")
    op.drop_table("pending_upload")
    op.drop_constraint(op.f("ck_run_run_status"), "run", type_="check")
    op.create_check_constraint(op.f("ck_run_run_status"), "run", _in("status", OLD_STATUSES))
    op.drop_column("run", "attempts")
    op.drop_column("run", "imported")

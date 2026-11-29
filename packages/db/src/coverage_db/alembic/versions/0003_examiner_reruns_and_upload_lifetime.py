"""Examiner re-runs per share link, and pending uploads kept for the signed URL's lifetime.

- `run.share_link_id`: the share link an examiner's re-run was started
  through; at most one re-run of a run per link (partial unique index).
- `pending_upload.completed_at`: a completed upload keeps its row (and its
  storage reservation) until the signed URL expires.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("run", sa.Column("share_link_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_run_share_link_id_share_link"),
        "run",
        "share_link",
        ["share_link_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_run_share_link_id"), "run", ["share_link_id"])
    op.create_index(
        "uq_run_rerun_of_id_share_link_id",
        "run",
        ["rerun_of_id", "share_link_id"],
        unique=True,
        postgresql_where=sa.text("share_link_id IS NOT NULL"),
    )
    op.add_column(
        "pending_upload", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("pending_upload", "completed_at")
    op.drop_index("uq_run_rerun_of_id_share_link_id", table_name="run")
    op.drop_index(op.f("ix_run_share_link_id"), table_name="run")
    op.drop_constraint(op.f("fk_run_share_link_id_share_link"), "run", type_="foreignkey")
    op.drop_column("run", "share_link_id")

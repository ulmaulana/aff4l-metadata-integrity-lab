"""Add local username/password columns alongside OAuth accounts.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USERNAME_MAX = 32
USERNAME_PATTERN = "^[a-z0-9][a-z0-9_-]{2,31}$"


def upgrade() -> None:
    op.add_column("user", sa.Column("username", sa.String(USERNAME_MAX), nullable=True))
    op.add_column("user", sa.Column("password_hash", sa.String(255), nullable=True))
    op.add_column(
        "user", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_unique_constraint(op.f("uq_user_username"), "user", ["username"])
    op.create_check_constraint(
        op.f("ck_user_username_format"),
        "user",
        f"username IS NULL OR username ~ '{USERNAME_PATTERN}'",
    )
    # Expand oauth_provider CHECK constraint to accept 'local' accounts alongside OAuth & system.
    op.drop_constraint(op.f("ck_user_oauth_provider"), "user", type_="check")
    op.create_check_constraint(
        op.f("ck_user_oauth_provider"),
        "user",
        "provider IN ('github', 'google', 'local', 'system')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_user_oauth_provider"), "user", type_="check")
    op.create_check_constraint(
        op.f("ck_user_oauth_provider"),
        "user",
        "provider IN ('github', 'google', 'system')",
    )
    op.drop_constraint(op.f("ck_user_username_format"), "user", type_="check")
    op.drop_constraint(op.f("uq_user_username"), "user", type_="unique")
    op.drop_column("user", "password_changed_at")
    op.drop_column("user", "password_hash")
    op.drop_column("user", "username")

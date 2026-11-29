"""Local accounts: usernames and Argon2id password hashes replace OAuth sign-in (ADR 0007).

- `user` gains `username` (lower-case, unique, checked against the username
  rules), `password_hash` (an Argon2id PHC string; NULL when the account
  cannot sign in), `password_changed_at`, `is_admin` and `is_system`. A system
  account never has a password (CHECK constraint).
- `user.provider`, `subject`, `email` and `role` are dropped with their
  constraints, and so is the `oauth_state` table. The OAuth provider and role
  enumerations were VARCHAR columns with CHECK constraints (0001), so no
  native enum type is left behind.
- Existing rows: the system account (provider `system`) stays the system
  account, with its subject (`demo`) as its username. Every other account is
  renamed `github-<subject>` or `google-<subject>`: lowered, every character
  outside `a-z 0-9 _ -` replaced by `-`, cut to 32 characters. It keeps its
  display name, loses its email and has no password, so it cannot sign in
  until the operator sets one with `manage reset-password`. Names are given
  with the system account first, then in id order; a name already given gets
  `-<id>` appended (cut to fit, then `-<id>-2`, `-<id>-3`, ... if needed), so
  the result depends on the rows alone.
- Nobody keeps the admin role: the old `role` column could be stale (the live
  check read COVERAGE_ADMIN_SUBJECTS), so admins are set again with
  `manage set-admin`.
- Every session ends: each was opened through an OAuth sign-in.

The downgrade is refused: usernames and password hashes cannot be turned back
into OAuth identities.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29
"""

import re
from collections.abc import Iterable, Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The username rules as of this revision (coverage_db.credentials), kept here so
# the migration does not change when the application code does.
USERNAME_MAX = 32
USERNAME_PATTERN = "^[a-z0-9][a-z0-9_-]{2,31}$"
_OUTSIDE_ALPHABET = re.compile(r"[^a-z0-9_-]")
SYSTEM_PROVIDER = "system"


def _cut(name: str) -> str:
    return _OUTSIDE_ALPHABET.sub("-", name.lower())[:USERNAME_MAX]


def _base_name(user_id: int, provider: str, subject: str) -> str:
    name = _cut(subject) if provider == SYSTEM_PROVIDER else _cut(f"{provider}-{subject}")
    if re.fullmatch(USERNAME_PATTERN, name):
        return name
    return _cut(f"{provider}-{user_id}")  # e.g. a system subject too short to be a name


def usernames_for(rows: Iterable[tuple[int, str, str]]) -> dict[int, str]:
    """Usernames for (id, provider, subject) rows given in assignment order."""
    taken: set[str] = set()
    names: dict[int, str] = {}
    for user_id, provider, subject in rows:
        base = _base_name(user_id, provider, subject)
        name, attempt = base, 1
        while name in taken:
            suffix = f"-{user_id}" if attempt == 1 else f"-{user_id}-{attempt}"
            name = base[: USERNAME_MAX - len(suffix)] + suffix
            attempt += 1
        taken.add(name)
        names[user_id] = name
    return names


def upgrade() -> None:
    if op.get_context().as_sql:
        raise NotImplementedError(
            "0004 renames existing accounts row by row and cannot be rendered as SQL; "
            "run `alembic upgrade head` against the database."
        )
    op.add_column("user", sa.Column("username", sa.String(USERNAME_MAX), nullable=True))
    op.add_column("user", sa.Column("password_hash", sa.String(255), nullable=True))
    op.add_column(
        "user", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "user", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "user", sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false())
    )

    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, provider, subject FROM \"user\" ORDER BY provider <> 'system', id")
    ).all()
    for user_id, username in usernames_for(
        (int(user_id), str(provider), str(subject)) for user_id, provider, subject in rows
    ).items():
        bind.execute(
            sa.text('UPDATE "user" SET username = :username WHERE id = :id'),
            {"username": username, "id": user_id},
        )
    bind.execute(sa.text("UPDATE \"user\" SET is_system = (provider = 'system')"))

    op.alter_column("user", "username", nullable=False)
    op.create_unique_constraint(op.f("uq_user_username"), "user", ["username"])
    op.create_check_constraint(
        op.f("ck_user_username_format"), "user", f"username ~ '{USERNAME_PATTERN}'"
    )
    op.create_check_constraint(
        op.f("ck_user_system_without_password"), "user", "NOT is_system OR password_hash IS NULL"
    )

    op.drop_constraint(op.f("uq_user_provider_subject"), "user", type_="unique")
    op.drop_constraint(op.f("ck_user_oauth_provider"), "user", type_="check")
    op.drop_constraint(op.f("ck_user_user_role"), "user", type_="check")
    for column in ("provider", "subject", "email", "role"):
        op.drop_column("user", column)
    op.drop_table("oauth_state")
    op.execute(sa.text("DELETE FROM session"))


def downgrade() -> None:
    raise RuntimeError(
        "Downgrade to 0003 refused: revision 0003 signs in through GitHub and Google "
        "OAuth and has no usernames or password hashes; local accounts cannot be turned "
        "back into OAuth identities. Restore a backup taken before the upgrade to 0004 "
        "instead (docs/operations/backup-and-restore.md)."
    )

"""Accounts and server-side sessions (PRD F1, ADR 0007).

An account signs in with its username and password; the password is stored
only as an Argon2id PHC string (coverage_db.credentials). Usernames passed to
this module are already in their stored, lower-case form.

Sessions expire 14 days after their last use. The cookie carries a random
token; only its SHA-256 is stored. An account keeps at most its 10 newest
sessions. The built-in system account owns the public demonstration run set;
it has no password and never has a session.

The account row is the lock that orders sign-ins against changes to the
account: `set_password` and `mark_for_deletion` update the row, and sign-in,
sign-out everywhere and password changes take it with `lock_user` before they
create or remove sessions, so a sign-in checked against an old password can
never leave a session behind.
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, SQLModel, col, select

from coverage_db.credentials import SYSTEM_USERNAME
from coverage_db.models import (
    AuditEvent,
    Container,
    Mutation,
    PendingUpload,
    Run,
    RunAttachment,
    RunSet,
    ShareLink,
    User,
    UserSession,
)
from coverage_db.tokens import hash_token, new_token

SESSION_IDLE_EXPIRY = dt.timedelta(days=14)
SESSION_TOUCH_INTERVAL = dt.timedelta(minutes=5)
MAX_SESSIONS_PER_ACCOUNT = 10

SYSTEM_DISPLAY_NAME = "AFF4-L Coverage Lab demonstration"


class SystemAccountMissing(Exception):
    """The system account's username belongs to an ordinary account (never expected)."""


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """A new session: the cookie token and CSRF token are only available here."""

    token: str
    csrf_token: str
    record: UserSession


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    record: UserSession
    user: User


def create_user(
    session: Session,
    *,
    username: str,
    display_name: str,
    password_hash: str | None,
    now: dt.datetime,
) -> User | None:
    """Create an account; None when the username is taken (also by one awaiting deletion)."""
    statement = (
        pg_insert(User)
        .values(
            username=username,
            display_name=display_name,
            password_hash=password_hash,
            password_changed_at=now if password_hash is not None else None,
            is_admin=False,
            is_system=False,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["username"])
        .returning(col(User.id))
    )
    user_id = session.exec(statement).scalar_one_or_none()
    if user_id is None:
        return None
    return session.get(User, user_id, populate_existing=True)


def ensure_system_user(session: Session, now: dt.datetime) -> User:
    """The built-in account that owns the public demonstration run set."""
    statement = (
        pg_insert(User)
        .values(
            username=SYSTEM_USERNAME,
            display_name=SYSTEM_DISPLAY_NAME,
            password_hash=None,
            is_admin=False,
            is_system=True,
            created_at=now,
        )
        .on_conflict_do_update(
            index_elements=["username"],
            set_={"display_name": SYSTEM_DISPLAY_NAME},
            where=col(User.is_system).is_(True),
        )
        .returning(col(User.id))
    )
    user_id = session.exec(statement).scalar_one_or_none()
    user = None if user_id is None else session.get(User, user_id, populate_existing=True)
    if user is None:
        raise SystemAccountMissing(f"the username {SYSTEM_USERNAME!r} is not the system account")
    return user


def get_user(session: Session, user_id: int) -> User | None:
    return session.exec(select(User).where(User.id == user_id)).first()


def get_user_by_username(session: Session, username: str) -> User | None:
    """The account with this (stored, lower-case) username, deleted or not."""
    return session.exec(select(User).where(User.username == username)).first()


def lock_user(session: Session, user_id: int) -> User | None:
    """Lock the account row for the rest of the transaction and reload it.

    Serializes quota checks, and sign-ins against password changes, resets,
    deletion and sign-out everywhere. The returned row (the same object the
    session already holds, if any) carries the values committed before the lock.
    """
    statement = (
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return session.exec(statement).first()


def set_password(session: Session, user_id: int, password_hash: str, now: dt.datetime) -> bool:
    """Store a new password hash for an ordinary account that is not being deleted.

    False for the system account and for an account that is gone or marked for deletion.
    """
    result = session.exec(
        update(User)
        .where(
            col(User.id) == user_id,
            col(User.is_system).is_(False),
            col(User.deleted_at).is_(None),
        )
        .values(password_hash=password_hash, password_changed_at=now)
    )
    return bool(result.rowcount)


def upgrade_password_hash(session: Session, user_id: int, old_hash: str, new_hash: str) -> bool:
    """Replace a hash made with old parameters, unless the password changed meanwhile."""
    result = session.exec(
        update(User)
        .where(col(User.id) == user_id, col(User.password_hash) == old_hash)
        .values(password_hash=new_hash)
    )
    return bool(result.rowcount)


def set_admin(session: Session, user_id: int, is_admin: bool) -> bool:
    """Grant or revoke the admin role of an ordinary account that is not being deleted."""
    result = session.exec(
        update(User)
        .where(
            col(User.id) == user_id,
            col(User.is_system).is_(False),
            col(User.deleted_at).is_(None),
        )
        .values(is_admin=is_admin)
    )
    return bool(result.rowcount)


def usernames_by_id(session: Session, user_ids: Iterable[int]) -> dict[int, str]:
    wanted = sorted(set(user_ids))
    if not wanted:
        return {}
    rows = session.exec(select(User.id, User.username).where(col(User.id).in_(wanted))).all()
    return {int(user_id): str(username) for user_id, username in rows}


def create_session(session: Session, user_id: int, now: dt.datetime) -> IssuedSession:
    """A new session; the account's oldest sessions beyond the newest 10 are removed."""
    token = new_token()
    csrf_token = new_token()
    record = UserSession(
        token_hash=hash_token(token),
        user_id=user_id,
        csrf_token=csrf_token,
        created_at=now,
        last_seen_at=now,
        expires_at=now + SESSION_IDLE_EXPIRY,
    )
    session.add(record)
    session.flush()
    newest = (
        select(UserSession.id)
        .where(UserSession.user_id == user_id)
        .order_by(col(UserSession.created_at).desc(), col(UserSession.id).desc())
        .limit(MAX_SESSIONS_PER_ACCOUNT)
    )
    session.exec(
        delete(UserSession).where(
            col(UserSession.user_id) == user_id, col(UserSession.id).not_in(newest)
        )
    )
    return IssuedSession(token=token, csrf_token=csrf_token, record=record)


def resolve_session(session: Session, token: str, now: dt.datetime) -> AuthenticatedSession | None:
    """The live session for a cookie token, with its account; None when expired or deleted."""
    statement = (
        select(UserSession, User)
        .join(User, col(User.id) == col(UserSession.user_id))
        .where(
            UserSession.token_hash == hash_token(token),
            col(UserSession.expires_at) > now,
            col(User.deleted_at).is_(None),
            col(User.is_system).is_(False),
        )
    )
    row = session.exec(statement).first()
    if row is None:
        return None
    record, user = row
    return AuthenticatedSession(record=record, user=user)


def touch_session(session: Session, record: UserSession, now: dt.datetime) -> bool:
    """Extend the idle expiry. Writes at most once per five minutes; True when it wrote."""
    if now - record.last_seen_at < SESSION_TOUCH_INTERVAL:
        return False
    record.last_seen_at = now
    record.expires_at = now + SESSION_IDLE_EXPIRY
    session.add(record)
    session.flush()
    return True


def revoke_session(session: Session, token: str) -> None:
    session.exec(delete(UserSession).where(col(UserSession.token_hash) == hash_token(token)))


def revoke_user_sessions(session: Session, user_id: int) -> int:
    """Sign out everywhere: remove every session of one account."""
    result = session.exec(delete(UserSession).where(col(UserSession.user_id) == user_id))
    return int(result.rowcount or 0)


def mark_for_deletion(session: Session, user_id: int, now: dt.datetime) -> bool:
    """Mark an account for deletion and end its sessions; maintenance removes its data."""
    result = session.exec(
        update(User)
        .where(col(User.id) == user_id, col(User.deleted_at).is_(None))
        .values(deleted_at=now)
    )
    revoke_user_sessions(session, user_id)
    return bool(result.rowcount)


def set_suspended(session: Session, user_id: int, suspended: bool, now: dt.datetime) -> bool:
    result = session.exec(
        update(User)
        .where(col(User.id) == user_id, col(User.deleted_at).is_(None))
        .values(suspended_at=now if suspended else None)
    )
    return bool(result.rowcount)


def accounts_marked_for_deletion(session: Session) -> list[int]:
    return list(
        session.exec(
            select(User.id).where(col(User.deleted_at).is_not(None)).order_by(col(User.id))
        ).all()
    )


def _row(model: SQLModel, exclude: frozenset[str] = frozenset()) -> dict[str, Any]:
    data: dict[str, Any] = model.model_dump(mode="json")
    return {key: value for key, value in data.items() if key not in exclude}


def export_account(session: Session, user_id: int) -> dict[str, Any]:
    """Every row that belongs to one account, as JSON-ready data (PRD F1).

    The password hash, stored paths and token hashes are left out: they are
    internal, not data the user provided or produced. Other accounts' rows are
    never included.
    """
    user = get_user(session, user_id)
    if user is None:
        raise LookupError("account not found")

    def owned(model: type[Any]) -> list[dict[str, Any]]:
        rows = session.exec(select(model).where(model.owner_id == user_id).order_by(model.id)).all()
        return [_row(row, frozenset({"storage_path", "token_hash", "object_key"})) for row in rows]

    sessions = session.exec(
        select(UserSession).where(UserSession.user_id == user_id).order_by(col(UserSession.id))
    ).all()
    events = session.exec(
        select(AuditEvent).where(AuditEvent.actor_id == user_id).order_by(col(AuditEvent.id))
    ).all()
    requested = session.exec(
        select(Run)
        .where(Run.requested_by_id == user_id, Run.owner_id != user_id)
        .order_by(col(Run.id))
    ).all()
    return {
        "account": _row(user, frozenset({"password_hash"})),
        "sessions": [_row(item, frozenset({"token_hash", "csrf_token"})) for item in sessions],
        "containers": owned(Container),
        "mutations": owned(Mutation),
        "run_sets": owned(RunSet),
        "runs": owned(Run),
        "runs_requested_in_shared_run_sets": [
            {"id": run.id, "run_set_id": run.run_set_id, "created_at": run.created_at.isoformat()}
            for run in requested
        ],
        "run_attachments": owned(RunAttachment),
        "pending_uploads": owned(PendingUpload),
        "share_links": owned(ShareLink),
        "audit_events": [_row(event) for event in events],
    }


def count_users(session: Session) -> int:
    return int(
        session.exec(
            select(func.count()).select_from(User).where(col(User.is_system).is_(False))
        ).one()
    )

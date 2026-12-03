"""Accounts, server-side sessions and sign-in states (PRD F1).

Sessions expire 14 days after their last use. The cookie carries a random
token; only its SHA-256 is stored. A sign-in in progress keeps its state, PKCE
verifier and nonce here for ten minutes, and each state can be used once.
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, SQLModel, col, select

from coverage_db.enums import OAuthProvider, Role
from coverage_db.models import (
    AuditEvent,
    Container,
    Mutation,
    OAuthState,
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
OAUTH_STATE_LIFETIME = dt.timedelta(minutes=10)

SYSTEM_SUBJECT = "demo"
SYSTEM_DISPLAY_NAME = "AFF4-L Coverage Lab demonstration"

MAX_DISPLAY_NAME = 255
MAX_EMAIL = 320


class AccountUnavailable(Exception):
    """The account is marked for deletion and cannot sign in until it is removed."""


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


def role_for(
    provider: OAuthProvider, subject: str, admin_subjects: Iterable[tuple[OAuthProvider, str]]
) -> Role:
    return Role.ADMIN if (provider, subject) in set(admin_subjects) else Role.USER


def upsert_oauth_user(
    session: Session,
    *,
    provider: OAuthProvider,
    subject: str,
    display_name: str,
    email: str | None,
    role: Role,
    now: dt.datetime,
) -> User:
    """Create the account on first sign-in, else refresh its display name, email and role.

    Raises AccountUnavailable when the account is marked for deletion.
    """
    name = (display_name.strip() or subject)[:MAX_DISPLAY_NAME]
    mail = email[:MAX_EMAIL] if email else None
    statement = (
        pg_insert(User)
        .values(
            provider=provider,
            subject=subject,
            display_name=name,
            email=mail,
            role=role,
            created_at=now,
        )
        .on_conflict_do_update(
            index_elements=["provider", "subject"],
            set_={"display_name": name, "email": mail, "role": role},
            where=col(User.deleted_at).is_(None),
        )
        .returning(col(User.id))
    )
    user_id = session.exec(statement).scalar_one_or_none()
    if user_id is None:
        raise AccountUnavailable("the account is being deleted")
    user = session.get(User, user_id, populate_existing=True)
    if user is None:  # pragma: no cover - the row was just written in this transaction
        raise AccountUnavailable("the account disappeared during sign-in")
    return user


def ensure_system_user(session: Session, now: dt.datetime) -> User:
    """The built-in account that owns the public demonstration run set."""
    return upsert_oauth_user(
        session,
        provider=OAuthProvider.SYSTEM,
        subject=SYSTEM_SUBJECT,
        display_name=SYSTEM_DISPLAY_NAME,
        email=None,
        role=Role.USER,
        now=now,
    )


def get_user(session: Session, user_id: int) -> User | None:
    return session.exec(select(User).where(User.id == user_id)).first()


def get_user_by_username(session: Session, username: str) -> User | None:
    return session.exec(select(User).where(col(User.username) == username)).first()


def create_local_user(
    session: Session,
    *,
    username: str,
    display_name: str,
    password_hash: str,
    role: Role,
    now: dt.datetime,
) -> User | None:
    """Insert a local username/password account, or return None if the username is taken."""
    statement = (
        pg_insert(User)
        .values(
            provider=OAuthProvider.LOCAL,
            subject=username,
            username=username,
            password_hash=password_hash,
            password_changed_at=now,
            display_name=display_name[:MAX_DISPLAY_NAME],
            email=None,
            role=role,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["username"])
        .returning(col(User.id))
    )
    user_id = session.exec(statement).scalar_one_or_none()
    if user_id is None:
        return None
    return session.get(User, user_id, populate_existing=True)


def upgrade_password_hash(session: Session, user_id: int, password_hash: str) -> None:
    """Upgrade a stored Argon2id hash after a successful sign-in without ending sessions."""
    session.exec(update(User).where(col(User.id) == user_id).values(password_hash=password_hash))


def set_user_password(
    session: Session,
    user_id: int,
    password_hash: str,
    now: dt.datetime,
    *,
    keep_session_id: int | None = None,
) -> int:
    """Update a user's password hash and revoke every other session; returns sessions ended."""
    session.exec(
        update(User)
        .where(col(User.id) == user_id)
        .values(password_hash=password_hash, password_changed_at=now)
    )
    query = delete(UserSession).where(col(UserSession.user_id) == user_id)
    if keep_session_id is not None:
        query = query.where(col(UserSession.id) != keep_session_id)
    result = session.exec(query)
    return int(result.rowcount or 0)


def set_user_admin(session: Session, username: str, *, is_admin: bool) -> User | None:
    """Grant or revoke the admin role for a local account by username."""
    user = get_user_by_username(session, username)
    if user is None or user.deleted_at is not None:
        return None
    user.role = Role.ADMIN if is_admin else Role.USER
    session.add(user)
    session.flush()
    return user


def lock_user(session: Session, user_id: int) -> User | None:
    """Lock the account row for the rest of the transaction (serializes quota checks)."""
    return session.exec(select(User).where(User.id == user_id).with_for_update()).first()


def create_session(session: Session, user_id: int, now: dt.datetime) -> IssuedSession:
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


def create_oauth_state(
    session: Session,
    *,
    provider: OAuthProvider,
    code_verifier: str,
    nonce: str,
    next_path: str,
    now: dt.datetime,
) -> str:
    """Store a sign-in in progress and return its state token."""
    state = new_token()
    session.add(
        OAuthState(
            state_hash=hash_token(state),
            provider=provider,
            code_verifier=code_verifier,
            nonce=nonce,
            next_path=next_path,
            created_at=now,
            expires_at=now + OAUTH_STATE_LIFETIME,
        )
    )
    session.flush()
    return state


def consume_oauth_state(
    session: Session, *, provider: OAuthProvider, state: str, now: dt.datetime
) -> OAuthState | None:
    """Remove and return a live sign-in state; None when unknown, used or expired."""
    statement = (
        delete(OAuthState)
        .where(
            col(OAuthState.state_hash) == hash_token(state),
            col(OAuthState.provider) == provider,
        )
        .returning(OAuthState)
    )
    found = session.exec(statement).scalars().first()
    if not isinstance(found, OAuthState) or found.expires_at <= now:
        return None
    return found


def mark_for_deletion(session: Session, user_id: int, now: dt.datetime) -> bool:
    """Mark an account for deletion and end its sessions; the worker removes its data."""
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

    Stored paths and token hashes are left out: they are internal, not data the
    user provided or produced. Other accounts' rows are never included.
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
            select(func.count()).select_from(User).where(col(User.provider) != OAuthProvider.SYSTEM)
        ).one()
    )

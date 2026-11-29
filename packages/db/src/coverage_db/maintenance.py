"""Maintenance (PRD section 8), called hourly by Supabase pg_cron through
`POST /api/internal/maintenance`, and by `python -m coverage_api.manage`.

- `purge_expired_uploads`: containers whose 14-day retention ended, with
  everything derived from them and their objects.
- `purge_deleted_accounts`: accounts marked for deletion, or listed in the
  erasure ledger after a restore, with every row and object they own (hourly,
  so data is gone within 24 hours).
- `expire_sessions`: idle sessions and old rate-limit windows.
- `expire_pending_uploads`: signed uploads never completed, with their objects.
- `sweep_orphan_objects`: objects no row refers to, e.g. after a crash between
  a commit and an object removal.

Each function commits its own transactions and removes objects only after the
rows are gone. A storage failure never stops maintenance: it is logged, the
step it happened in reports what it did before, and the next steps run.
"""

import contextlib
import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import delete, or_
from sqlmodel import Session, col, select

from coverage_db.accounts import accounts_marked_for_deletion
from coverage_db.audit import record_event
from coverage_db.containers import attachment_paths_for_runs
from coverage_db.enums import AuditAction, RunStatus
from coverage_db.erasure import apply_ledger, prune_ledger
from coverage_db.models import (
    Container,
    Mutation,
    PendingUpload,
    Run,
    RunAttachment,
    User,
    UserSession,
)
from coverage_db.rate_limit import purge_windows
from coverage_db.storage import LocalObjectStore, ObjectStore, StorageError, unit_of_work
from coverage_db.uploads import expired_pending_uploads, pending_keys

ORPHAN_GRACE = dt.timedelta(hours=1)

logger = logging.getLogger("coverage_db.maintenance")


@dataclass(frozen=True, slots=True)
class MaintenanceReport:
    expired_containers: int
    deleted_accounts: int
    expired_sessions: int
    expired_uploads: int
    orphan_objects: int


def purge_expired_uploads(session: Session, store: ObjectStore, now: dt.datetime) -> int:
    """Delete expired containers, their mutations, runs and objects. Returns containers removed."""
    with unit_of_work(session, store) as files:
        expired = list(
            session.exec(
                select(Container.id)
                .where(col(Container.expires_at).is_not(None), col(Container.expires_at) <= now)
                .with_for_update(skip_locked=True)
            ).all()
        )
        if not expired:
            return 0
        derived = select(Mutation.mutated_container_id).where(
            col(Mutation.source_container_id).in_(expired)
        )
        doomed_ids = sorted(set(expired) | set(session.exec(derived).all()))
        mutation_ids = select(Mutation.id).where(
            or_(
                col(Mutation.source_container_id).in_(doomed_ids),
                col(Mutation.mutated_container_id).in_(doomed_ids),
            )
        )
        keys = list(
            session.exec(
                select(Container.storage_path).where(col(Container.id).in_(doomed_ids))
            ).all()
        )
        keys += attachment_paths_for_runs(session, col(Run.mutation_id).in_(mutation_ids))
        session.exec(delete(Container).where(col(Container.id).in_(doomed_ids)))
        record_event(
            session,
            AuditAction.PURGE,
            actor_id=None,
            now=now,
            target_type="container",
            details={"reason": "upload_retention", "containers": len(doomed_ids)},
        )
        files.remove_after_commit(keys)
        return len(doomed_ids)


def purge_account(session: Session, store: ObjectStore, user_id: int, now: dt.datetime) -> bool:
    """Remove one account marked for deletion with all its rows and objects."""
    with unit_of_work(session, store) as files:
        user = session.exec(
            select(User)
            .where(User.id == user_id, col(User.deleted_at).is_not(None))
            .with_for_update(skip_locked=True)
        ).first()
        if user is None:
            return False
        keys = list(
            session.exec(select(Container.storage_path).where(Container.owner_id == user_id)).all()
        )
        keys += list(
            session.exec(
                select(RunAttachment.storage_path).where(RunAttachment.owner_id == user_id)
            ).all()
        )
        keys += list(
            session.exec(
                select(PendingUpload.object_key).where(PendingUpload.owner_id == user_id)
            ).all()
        )
        keys += attachment_paths_for_runs(session, col(Run.owner_id) == user_id)
        # Runs this account started in other accounts' shared run sets but that never ran.
        session.exec(
            delete(Run).where(
                col(Run.requested_by_id) == user_id,
                col(Run.owner_id) != user_id,
                col(Run.status).in_(
                    (RunStatus.PENDING, RunStatus.AWAITING_MANUAL, RunStatus.AWAITING_IMPORT)
                ),
            )
        )
        session.exec(delete(User).where(col(User.id) == user_id))
        record_event(
            session,
            AuditAction.PURGE,
            actor_id=None,
            now=now,
            target_type="user",
            target_id=user_id,
            details={"reason": "account_deletion", "objects": len(keys)},
        )
        files.remove_after_commit(sorted(set(keys)))
    if isinstance(store, LocalObjectStore):
        store.remove_owner_directory(user_id)
    return True


def purge_deleted_accounts(
    session: Session, store: ObjectStore, now: dt.datetime, ledger_key: bytes
) -> int:
    """Remove every account marked for deletion, or listed in the erasure ledger.

    Accounts a restored backup brought back are found through the ledger
    (coverage_db.erasure, keyed with `ledger_key`); ledger entries older than
    8 days are then removed. If the ledger cannot be read, the marked accounts
    are still purged. Returns the number of accounts removed.
    """
    try:
        apply_ledger(session, store, now, ledger_key)
    except StorageError:
        session.rollback()
        logger.warning("maintenance_storage_failed", extra={"step": "apply_ledger"})
    removed = 0
    for user_id in accounts_marked_for_deletion(session):
        session.rollback()  # end the read transaction before each purge
        if purge_account(session, store, user_id, now):
            removed += 1
    try:
        prune_ledger(store, now)
    except StorageError:
        logger.warning("maintenance_storage_failed", extra={"step": "prune_ledger"})
    return removed


def expire_sessions(session: Session, now: dt.datetime) -> int:
    """Delete idle sessions and old rate-limit windows."""
    sessions = session.exec(delete(UserSession).where(col(UserSession.expires_at) <= now))
    windows = purge_windows(session, now)
    session.commit()
    return int(sessions.rowcount or 0) + windows


def expire_pending_uploads(session: Session, store: ObjectStore, now: dt.datetime) -> int:
    """Delete upload rows whose signed URL expired (completed or not), with any object
    still under their key."""
    with unit_of_work(session, store) as files:
        expired = expired_pending_uploads(session, now)
        if not expired:
            return 0
        session.exec(
            delete(PendingUpload).where(col(PendingUpload.id).in_([u.id for u in expired]))
        )
        files.remove_after_commit([upload.object_key for upload in expired])
        return len(expired)


def sweep_orphan_objects(
    session: Session, store: ObjectStore, now: dt.datetime, *, grace: dt.timedelta = ORPHAN_GRACE
) -> int:
    """Remove stored objects that no row refers to and that are older than the grace period."""
    referenced = set(session.exec(select(Container.storage_path)).all())
    referenced |= set(session.exec(select(RunAttachment.storage_path)).all())
    referenced |= pending_keys(session)
    session.rollback()
    orphans = [
        stored.key
        for stored in store.list_objects()
        if stored.key not in referenced and stored.modified_at < now - grace
    ]
    with contextlib.suppress(StorageError):
        if orphans:
            store.delete(orphans)
            return len(orphans)
    return 0


def _step(session: Session, name: str, step: Callable[[], int]) -> int:
    """Run one step; a storage failure is logged and counted as nothing done."""
    try:
        return step()
    except StorageError:
        session.rollback()
        logger.warning("maintenance_storage_failed", extra={"step": name})
        return 0


def run_maintenance(
    session: Session, store: ObjectStore, now: dt.datetime, ledger_key: bytes
) -> MaintenanceReport:
    """Every maintenance step, in order; each runs even when an earlier one hit storage errors."""
    return MaintenanceReport(
        expired_containers=_step(
            session, "expired_containers", lambda: purge_expired_uploads(session, store, now)
        ),
        deleted_accounts=_step(
            session,
            "deleted_accounts",
            lambda: purge_deleted_accounts(session, store, now, ledger_key),
        ),
        expired_sessions=_step(session, "expired_sessions", lambda: expire_sessions(session, now)),
        expired_uploads=_step(
            session, "expired_uploads", lambda: expire_pending_uploads(session, store, now)
        ),
        orphan_objects=_step(
            session, "orphan_objects", lambda: sweep_orphan_objects(session, store, now)
        ),
    )

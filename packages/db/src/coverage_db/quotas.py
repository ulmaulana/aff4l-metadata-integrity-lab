"""Per-user quotas (PRD section 9).

- Storage: 200 MB (MiB) of container and attachment files owned by the user,
  plus the `max_bytes` of every signed upload URL issued to the user that has
  not expired yet (completed or not), because such a URL can still store an
  object of that size.
- Runs: 200 runs requested by the user per UTC calendar day.
- Queue: at most 20 of the user's runs are in the job queue at once. Further
  automated runs wait as `pending` and enter the queue as earlier ones finish,
  so this quota throttles instead of refusing.

The request rate limit (120 per IP per minute) is enforced by the API.
Callers lock the account row (`accounts.lock_user`) before checking, so two
concurrent requests cannot both pass a check that only one of them fits.
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func
from sqlmodel import Session, col, select

from coverage_db.enums import RunStatus
from coverage_db.models import Container, PendingUpload, Run, RunAttachment

MIB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class QuotaLimits:
    storage_bytes: int = 200 * MIB
    runs_per_day: int = 200
    queued_jobs: int = 20


DEFAULT_QUOTAS = QuotaLimits()


class QuotaKind(StrEnum):
    STORAGE = "storage"
    RUNS_PER_DAY = "runs_per_day"


class QuotaExceeded(Exception):
    def __init__(self, kind: QuotaKind, *, limit: int, used: int, requested: int) -> None:
        super().__init__(f"{kind.value} quota: {used} used, {requested} requested, limit {limit}")
        self.kind = kind
        self.limit = limit
        self.used = used
        self.requested = requested


@dataclass(frozen=True, slots=True)
class Usage:
    storage_bytes: int
    runs_today: int
    queued_jobs: int
    pending_runs: int
    reserved_bytes: int = 0
    """Reserved by signed upload URLs that have not been removed yet."""


ACTIVE_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING)


def day_start(now: dt.datetime) -> dt.datetime:
    utc = now.astimezone(dt.UTC)
    return utc.replace(hour=0, minute=0, second=0, microsecond=0)


def storage_used(session: Session, user_id: int) -> int:
    containers = session.exec(
        select(func.coalesce(func.sum(Container.size), 0)).where(Container.owner_id == user_id)
    ).one()
    attachments = session.exec(
        select(func.coalesce(func.sum(RunAttachment.size), 0)).where(
            RunAttachment.owner_id == user_id
        )
    ).one()
    return int(containers) + int(attachments)


def reserved_bytes(session: Session, user_id: int, *, exclude_upload_id: int | None = None) -> int:
    """The `max_bytes` of the user's pending upload rows (each URL may still store that much)."""
    statement = select(func.coalesce(func.sum(PendingUpload.max_bytes), 0)).where(
        PendingUpload.owner_id == user_id
    )
    if exclude_upload_id is not None:
        statement = statement.where(col(PendingUpload.id) != exclude_upload_id)
    return int(session.exec(statement).one())


def runs_today(session: Session, user_id: int, now: dt.datetime) -> int:
    return int(
        session.exec(
            select(func.count())
            .select_from(Run)
            .where(Run.requested_by_id == user_id, col(Run.created_at) >= day_start(now))
        ).one()
    )


def active_jobs(session: Session, user_id: int) -> int:
    return int(
        session.exec(
            select(func.count())
            .select_from(Run)
            .where(Run.requested_by_id == user_id, col(Run.status).in_(ACTIVE_STATUSES))
        ).one()
    )


def pending_runs(session: Session, user_id: int) -> int:
    return int(
        session.exec(
            select(func.count())
            .select_from(Run)
            .where(Run.requested_by_id == user_id, Run.status == RunStatus.PENDING)
        ).one()
    )


def usage(session: Session, user_id: int, now: dt.datetime) -> Usage:
    return Usage(
        storage_bytes=storage_used(session, user_id),
        runs_today=runs_today(session, user_id, now),
        queued_jobs=active_jobs(session, user_id),
        pending_runs=pending_runs(session, user_id),
        reserved_bytes=reserved_bytes(session, user_id),
    )


def usage_for_users(
    session: Session, user_ids: Iterable[int], now: dt.datetime
) -> dict[int, Usage]:
    """Usage of several accounts in four grouped queries (admin user list)."""
    ids = sorted(set(user_ids))
    if not ids:
        return {}
    container_bytes = dict(
        session.exec(
            select(Container.owner_id, func.sum(Container.size))
            .where(col(Container.owner_id).in_(ids))
            .group_by(col(Container.owner_id))
        ).all()
    )
    attachment_bytes = dict(
        session.exec(
            select(RunAttachment.owner_id, func.sum(RunAttachment.size))
            .where(col(RunAttachment.owner_id).in_(ids))
            .group_by(col(RunAttachment.owner_id))
        ).all()
    )
    reserved = dict(
        session.exec(
            select(PendingUpload.owner_id, func.sum(PendingUpload.max_bytes))
            .where(col(PendingUpload.owner_id).in_(ids))
            .group_by(col(PendingUpload.owner_id))
        ).all()
    )
    today = dict(
        session.exec(
            select(Run.requested_by_id, func.count())
            .where(col(Run.requested_by_id).in_(ids), col(Run.created_at) >= day_start(now))
            .group_by(col(Run.requested_by_id))
        ).all()
    )
    statuses = session.exec(
        select(Run.requested_by_id, Run.status, func.count())
        .where(
            col(Run.requested_by_id).in_(ids),
            col(Run.status).in_((*ACTIVE_STATUSES, RunStatus.PENDING)),
        )
        .group_by(col(Run.requested_by_id), col(Run.status))
    ).all()
    active: dict[int, int] = {}
    pending: dict[int, int] = {}
    for requester, status, count in statuses:
        if requester is None:
            continue
        target = pending if status is RunStatus.PENDING else active
        target[requester] = target.get(requester, 0) + int(count)
    return {
        user_id: Usage(
            storage_bytes=int(container_bytes.get(user_id) or 0)
            + int(attachment_bytes.get(user_id) or 0),
            runs_today=int(today.get(user_id) or 0),
            queued_jobs=active.get(user_id, 0),
            pending_runs=pending.get(user_id, 0),
            reserved_bytes=int(reserved.get(user_id) or 0),
        )
        for user_id in ids
    }


def check_storage(
    session: Session,
    user_id: int,
    additional_bytes: int,
    limits: QuotaLimits = DEFAULT_QUOTAS,
    *,
    exclude_upload_id: int | None = None,
) -> None:
    """Stored bytes plus upload reservations plus `additional_bytes` must fit the quota.

    `exclude_upload_id` leaves out the reservation of the upload being
    completed, whose bytes are the `additional_bytes`.
    """
    used = storage_used(session, user_id) + reserved_bytes(
        session, user_id, exclude_upload_id=exclude_upload_id
    )
    if used + additional_bytes > limits.storage_bytes:
        raise QuotaExceeded(
            QuotaKind.STORAGE, limit=limits.storage_bytes, used=used, requested=additional_bytes
        )


def check_runs(
    session: Session,
    user_id: int,
    additional_runs: int,
    now: dt.datetime,
    limits: QuotaLimits = DEFAULT_QUOTAS,
) -> None:
    used = runs_today(session, user_id, now)
    if used + additional_runs > limits.runs_per_day:
        raise QuotaExceeded(
            QuotaKind.RUNS_PER_DAY, limit=limits.runs_per_day, used=used, requested=additional_runs
        )

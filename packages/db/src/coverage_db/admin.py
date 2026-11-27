"""Read models for the admin pages (PRD F12): queue health and accounts with quota use."""

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, text
from sqlmodel import Session, col, select

from coverage_db.enums import OAuthProvider, RunStatus
from coverage_db.models import Run, User
from coverage_db.paging import Page, clamp
from coverage_db.quotas import Usage, usage_for_users

HEARTBEAT_WINDOW_SECONDS = 60


@dataclass(frozen=True, slots=True)
class QueueCount:
    queue: str
    status: str
    count: int


@dataclass(frozen=True, slots=True)
class FailedJob:
    job_id: int
    queue: str
    task_name: str
    run_id: int | None
    attempts: int
    failed_at: dt.datetime | None


@dataclass(frozen=True, slots=True)
class QueueStatus:
    jobs: list[QueueCount]
    live_workers: int
    oldest_waiting_at: dt.datetime | None
    run_statuses: dict[RunStatus, int]
    failures: list[FailedJob]


@dataclass(frozen=True, slots=True)
class AccountUsage:
    user: User
    usage: Usage


def _run_id(args: object) -> int | None:
    if isinstance(args, dict) and isinstance(args.get("run_id"), int):
        return int(args["run_id"])
    return None


def queue_status(session: Session, *, failure_limit: int = 20) -> QueueStatus:
    """Job counts per queue and status, live workers and the latest failed jobs."""
    jobs = [
        QueueCount(str(queue), str(status), int(count))
        for queue, status, count in session.connection()
        .execute(
            text(
                "SELECT queue_name, status::text, count(*) FROM procrastinate_jobs "
                "GROUP BY queue_name, status ORDER BY queue_name, status"
            )
        )
        .all()
    ]
    workers = (
        session.connection()
        .execute(
            text(
                "SELECT count(*) FROM procrastinate_workers "
                "WHERE last_heartbeat > now() - make_interval(secs => :window)"
            ).bindparams(window=HEARTBEAT_WINDOW_SECONDS)
        )
        .scalar_one()
    )
    oldest = (
        session.connection()
        .execute(
            text(
                "SELECT min(e.at) FROM procrastinate_jobs j "
                "JOIN procrastinate_events e ON e.job_id = j.id AND e.type = 'deferred' "
                "WHERE j.status = 'todo'"
            )
        )
        .scalar_one()
    )
    failures = [
        FailedJob(
            job_id=int(job_id),
            queue=str(queue),
            task_name=str(task_name),
            run_id=_run_id(args),
            attempts=int(attempts),
            failed_at=failed_at,
        )
        for job_id, queue, task_name, args, attempts, failed_at in session.connection()
        .execute(
            text(
                "SELECT j.id, j.queue_name, j.task_name, j.args, j.attempts, max(e.at) "
                "FROM procrastinate_jobs j "
                "LEFT JOIN procrastinate_events e ON e.job_id = j.id AND e.type = 'failed' "
                "WHERE j.status = 'failed' "
                "GROUP BY j.id ORDER BY max(e.at) DESC NULLS LAST, j.id DESC LIMIT :limit"
            ).bindparams(limit=failure_limit)
        )
        .all()
    ]
    run_statuses = {
        RunStatus(status): int(count)
        for status, count in session.exec(
            select(Run.status, func.count()).group_by(col(Run.status))
        ).all()
    }
    return QueueStatus(
        jobs=jobs,
        live_workers=int(workers),
        oldest_waiting_at=oldest,
        run_statuses=run_statuses,
        failures=failures,
    )


def list_accounts(
    session: Session, now: dt.datetime, *, limit: int | None = None, offset: int | None = None
) -> Page[AccountUsage]:
    """Accounts (not the system account) with their quota use, newest first."""
    limit, offset = clamp(limit, offset)
    condition = col(User.provider) != OAuthProvider.SYSTEM
    total = session.exec(select(func.count()).select_from(User).where(condition)).one()
    users = session.exec(
        select(User)
        .where(condition)
        .order_by(col(User.created_at).desc(), col(User.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    usage = usage_for_users(session, [user.id for user in users], now)
    return Page([AccountUsage(user, usage[user.id]) for user in users], int(total), limit, offset)

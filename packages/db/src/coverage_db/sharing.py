"""Run sets, share links and the public demonstration run set (PRD F8, F11).

A share link gives read-only access to one run set through a random token;
only the token's SHA-256 is stored, so the link is shown once when created. A
link stops working when it is revoked, the run set is deleted, or the owner's
account is suspended or marked for deletion.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func
from sqlmodel import Session, col, select

from coverage_db.containers import attachment_paths_for_runs
from coverage_db.models import Mutation, Run, RunSet, ShareLink, User
from coverage_db.paging import Page, clamp
from coverage_db.storage import Files
from coverage_db.tokens import hash_token, new_token


@dataclass(frozen=True, slots=True)
class SharedAccess:
    link: ShareLink
    run_set: RunSet


def add_run_set(
    session: Session,
    *,
    owner_id: int,
    name: str,
    plan: dict[str, Any],
    now: dt.datetime,
    is_demo: bool = False,
) -> RunSet:
    run_set = RunSet(owner_id=owner_id, name=name[:255], is_demo=is_demo, plan=plan, created_at=now)
    session.add(run_set)
    session.flush()
    return run_set


def get_run_set(
    session: Session, owner_id: int, run_set_id: int, *, for_update: bool = False
) -> RunSet | None:
    statement = select(RunSet).where(RunSet.owner_id == owner_id, RunSet.id == run_set_id)
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def list_run_sets(
    session: Session, owner_id: int, *, limit: int | None = None, offset: int | None = None
) -> Page[RunSet]:
    limit, offset = clamp(limit, offset)
    total = session.exec(
        select(func.count()).select_from(RunSet).where(RunSet.owner_id == owner_id)
    ).one()
    items = session.exec(
        select(RunSet)
        .where(RunSet.owner_id == owner_id)
        .order_by(col(RunSet.created_at).desc(), col(RunSet.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return Page(list(items), int(total), limit, offset)


def delete_run_set(session: Session, files: Files, owner_id: int, run_set_id: int) -> bool:
    """Delete a run set with its runs and share links. Its mutations and containers stay."""
    run_set = get_run_set(session, owner_id, run_set_id, for_update=True)
    if run_set is None:
        return False
    paths = attachment_paths_for_runs(session, col(Run.run_set_id) == run_set_id)
    session.exec(
        delete(RunSet).where(col(RunSet.owner_id) == owner_id, col(RunSet.id) == run_set_id)
    )
    session.flush()
    files.remove_after_commit(paths)
    return True


def latest_demo_run_set(session: Session) -> RunSet | None:
    """The newest demonstration run set, owned by the built-in system account."""
    return session.exec(
        select(RunSet)
        .join(User, col(User.id) == col(RunSet.owner_id))
        .where(
            col(RunSet.is_demo).is_(True),
            col(User.is_system).is_(True),
            col(User.deleted_at).is_(None),
        )
        .order_by(col(RunSet.created_at).desc(), col(RunSet.id).desc())
    ).first()


def demo_run_sets(session: Session) -> list[RunSet]:
    """Every demonstration run set of the system account, newest first."""
    return list(
        session.exec(
            select(RunSet)
            .join(User, col(User.id) == col(RunSet.owner_id))
            .where(col(RunSet.is_demo).is_(True), col(User.is_system).is_(True))
            .order_by(col(RunSet.created_at).desc(), col(RunSet.id).desc())
        ).all()
    )


def get_demo_run_set(session: Session, run_set_id: int) -> RunSet | None:
    """A demonstration run set (owned by the system account) by id, for admins."""
    return session.exec(
        select(RunSet)
        .join(User, col(User.id) == col(RunSet.owner_id))
        .where(
            RunSet.id == run_set_id,
            col(RunSet.is_demo).is_(True),
            col(User.is_system).is_(True),
        )
    ).first()


def run_set_container_ids(session: Session, run_set_id: int) -> set[int]:
    """Source and mutated containers of the run set's runs (downloadable through it)."""
    mutation_ids = select(Run.mutation_id).where(Run.run_set_id == run_set_id)
    rows = session.exec(
        select(Mutation.source_container_id, Mutation.mutated_container_id).where(
            col(Mutation.id).in_(mutation_ids)
        )
    ).all()
    return {int(container_id) for pair in rows for container_id in pair}


def create_share_link(
    session: Session, *, owner_id: int, run_set: RunSet, allow_rerun: bool, now: dt.datetime
) -> tuple[ShareLink, str]:
    """A new link for an owned run set and its token (returned once, never stored)."""
    if run_set.owner_id != owner_id:
        raise PermissionError("only the owner can share a run set")
    token = new_token()
    link = ShareLink(
        owner_id=owner_id,
        run_set_id=run_set.id,
        token_hash=hash_token(token),
        allow_rerun=allow_rerun,
        created_at=now,
    )
    session.add(link)
    session.flush()
    return link, token


def list_share_links(session: Session, owner_id: int, run_set_id: int) -> list[ShareLink]:
    return list(
        session.exec(
            select(ShareLink)
            .where(ShareLink.owner_id == owner_id, ShareLink.run_set_id == run_set_id)
            .order_by(col(ShareLink.created_at).desc(), col(ShareLink.id).desc())
        ).all()
    )


def revoke_share_link(
    session: Session, *, owner_id: int, run_set_id: int, link_id: int, now: dt.datetime
) -> ShareLink | None:
    link = session.exec(
        select(ShareLink)
        .where(
            ShareLink.owner_id == owner_id,
            ShareLink.run_set_id == run_set_id,
            ShareLink.id == link_id,
        )
        .with_for_update()
    ).first()
    if link is None:
        return None
    if link.revoked_at is None:
        link.revoked_at = now
        session.add(link)
        session.flush()
    return link


def resolve_share_token(session: Session, token: str) -> SharedAccess | None:
    """The run set behind a live share token; None for unknown or revoked links."""
    row = session.exec(
        select(ShareLink, RunSet)
        .join(RunSet, col(RunSet.id) == col(ShareLink.run_set_id))
        .join(User, col(User.id) == col(RunSet.owner_id))
        .where(
            ShareLink.token_hash == hash_token(token),
            col(ShareLink.revoked_at).is_(None),
            col(User.deleted_at).is_(None),
            col(User.suspended_at).is_(None),
        )
    ).first()
    if row is None:
        return None
    link, run_set = row
    return SharedAccess(link=link, run_set=run_set)

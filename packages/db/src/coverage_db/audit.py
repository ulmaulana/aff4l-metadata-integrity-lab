"""The audit log (PRD section 8): sign-in, upload, run, share, export and delete.

Events name the actor by account id and the target by type and id. Details hold
counts, enumeration values and ids only, never names, emails, tokens or file
contents. When an account is removed its events stay with the actor set to NULL.
"""

import datetime as dt
from typing import Any

from sqlalchemy import ColumnElement, func
from sqlmodel import Session, col, select

from coverage_db.enums import AuditAction
from coverage_db.models import AuditEvent
from coverage_db.paging import Page, clamp

_ALLOWED_DETAIL_TYPES = (str, int, float, bool, type(None))


def _check_details(details: dict[str, Any]) -> dict[str, Any]:
    for key, value in details.items():
        values = value if isinstance(value, list) else [value]
        if not all(isinstance(item, _ALLOWED_DETAIL_TYPES) for item in values):
            raise TypeError(f"audit detail {key!r} must be a scalar or a list of scalars")
    return details


def record_event(
    session: Session,
    action: AuditAction,
    *,
    actor_id: int | None,
    now: dt.datetime,
    target_type: str | None = None,
    target_id: int | str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        actor_id=actor_id,
        action=action.value,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id),
        details=_check_details(dict(details or {})),
        created_at=now,
    )
    session.add(event)
    session.flush()
    return event


def list_events(
    session: Session,
    *,
    limit: int | None = None,
    offset: int | None = None,
    action: AuditAction | None = None,
    actor_id: int | None = None,
) -> Page[AuditEvent]:
    limit, offset = clamp(limit, offset)
    conditions: list[ColumnElement[bool]] = []
    if action is not None:
        conditions.append(col(AuditEvent.action) == action.value)
    if actor_id is not None:
        conditions.append(col(AuditEvent.actor_id) == actor_id)
    total = session.exec(select(func.count()).select_from(AuditEvent).where(*conditions)).one()
    items = session.exec(
        select(AuditEvent)
        .where(*conditions)
        .order_by(col(AuditEvent.created_at).desc(), col(AuditEvent.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return Page(list(items), int(total), limit, offset)

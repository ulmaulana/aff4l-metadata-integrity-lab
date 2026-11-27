"""Direct-to-storage uploads (PRD F3, docs/adr/0005-hosting.md).

The api never receives an uploaded container itself: it issues a signed upload
URL for one new object key, records it here, and when the browser reports the
upload complete it reads the object into memory, validates it and either
records it or deletes it. A pending upload that is never completed expires and
maintenance removes its object.
"""

import datetime as dt

from sqlalchemy import delete, func
from sqlmodel import Session, col, select

from coverage_db.enums import UploadPurpose
from coverage_db.models import PendingUpload
from coverage_db.storage import FileKind, new_key

UPLOAD_URL_LIFETIME = dt.timedelta(minutes=15)
MAX_PENDING_UPLOADS = 10
"""Signed uploads one account may have open at once."""


def create_pending_upload(
    session: Session,
    *,
    owner_id: int,
    purpose: UploadPurpose,
    max_bytes: int,
    content_type: str,
    now: dt.datetime,
    display_name: str | None = None,
    run_id: int | None = None,
) -> PendingUpload:
    kind = FileKind.CONTAINER if purpose is UploadPurpose.CONTAINER else FileKind.ATTACHMENT
    upload = PendingUpload(
        owner_id=owner_id,
        purpose=purpose,
        object_key=new_key(owner_id, kind),
        max_bytes=max_bytes,
        content_type=content_type[:64],
        display_name=display_name[:255] if display_name else None,
        run_id=run_id,
        created_at=now,
        expires_at=now + UPLOAD_URL_LIFETIME,
    )
    session.add(upload)
    session.flush()
    return upload


def get_pending_upload(
    session: Session,
    owner_id: int,
    upload_id: int,
    purpose: UploadPurpose,
    now: dt.datetime,
    *,
    for_update: bool = False,
) -> PendingUpload | None:
    """A live pending upload of this owner for this purpose; None when unknown or expired."""
    statement = select(PendingUpload).where(
        PendingUpload.owner_id == owner_id,
        PendingUpload.id == upload_id,
        PendingUpload.purpose == purpose,
        col(PendingUpload.expires_at) > now,
    )
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def count_pending_uploads(session: Session, owner_id: int, now: dt.datetime) -> int:
    return int(
        session.exec(
            select(func.count())
            .select_from(PendingUpload)
            .where(PendingUpload.owner_id == owner_id, col(PendingUpload.expires_at) > now)
        ).one()
    )


def remove_pending_upload(session: Session, upload: PendingUpload) -> None:
    """Forget a pending upload (completed or rejected); the caller handles its object."""
    session.exec(delete(PendingUpload).where(col(PendingUpload.id) == upload.id))
    session.flush()


def expired_pending_uploads(session: Session, now: dt.datetime) -> list[PendingUpload]:
    return list(
        session.exec(
            select(PendingUpload)
            .where(col(PendingUpload.expires_at) <= now)
            .with_for_update(skip_locked=True)
        ).all()
    )


def pending_keys(session: Session) -> set[str]:
    """Object keys of every pending upload (not orphans while their URL may be used)."""
    return set(session.exec(select(PendingUpload.object_key)).all())

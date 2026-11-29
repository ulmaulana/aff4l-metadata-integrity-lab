"""Direct-to-storage uploads (PRD F3, docs/adr/0005-hosting.md).

The api never receives an uploaded container itself: it issues a signed upload
URL for one new object key and records it here with the URL's real expiry.
When the browser reports the upload complete, the api copies the object to a
fresh key inside the store, reads and validates the copy, records it or
deletes it, and deletes the object under the upload key.

The row stays until the signed URL expires, completed or not: until then the
URL could still be used, so the key is not an orphan and the row's
`max_bytes` stays reserved against the owner's storage quota. Maintenance then
removes the row and any object under its key.
"""

import datetime as dt

from sqlalchemy import delete, func
from sqlmodel import Session, col, select

from coverage_db.enums import UploadPurpose
from coverage_db.models import PendingUpload
from coverage_db.storage import FileKind, Files, new_key

UPLOAD_URL_LIFETIME = dt.timedelta(minutes=15)
"""Requested lifetime of a signed upload URL (Supabase fixes its own at two hours)."""
MAX_PENDING_UPLOADS = 10
"""Signed uploads one account may have open (not completed, not expired) at once."""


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
        col(PendingUpload.completed_at).is_(None),
    )
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def set_upload_expiry(session: Session, upload: PendingUpload, expires_at: dt.datetime) -> None:
    """Record the signed URL's real expiry (it may outlast the lifetime asked for)."""
    upload.expires_at = max(upload.expires_at, expires_at)
    session.add(upload)
    session.flush()


def count_pending_uploads(session: Session, owner_id: int, now: dt.datetime) -> int:
    """Open uploads of the owner: neither completed nor expired."""
    return int(
        session.exec(
            select(func.count())
            .select_from(PendingUpload)
            .where(
                PendingUpload.owner_id == owner_id,
                col(PendingUpload.expires_at) > now,
                col(PendingUpload.completed_at).is_(None),
            )
        ).one()
    )


def complete_pending_upload(session: Session, upload: PendingUpload, now: dt.datetime) -> None:
    """Mark an upload used (completed or refused). Its row stays until the URL expires."""
    upload.completed_at = now
    session.add(upload)
    session.flush()


def release_expired_uploads(session: Session, files: Files, owner_id: int, now: dt.datetime) -> int:
    """Forget the owner's uploads whose URL expired, removing their objects after the commit."""
    expired = session.exec(
        select(PendingUpload)
        .where(PendingUpload.owner_id == owner_id, col(PendingUpload.expires_at) <= now)
        .with_for_update(skip_locked=True)
    ).all()
    if not expired:
        return 0
    session.exec(delete(PendingUpload).where(col(PendingUpload.id).in_([u.id for u in expired])))
    session.flush()
    files.remove_after_commit([upload.object_key for upload in expired])
    return len(expired)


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

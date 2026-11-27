"""Helpers shared by the routers."""

import datetime as dt
import re
from collections.abc import Sequence
from typing import Any, Final

from fastapi import UploadFile
from fastapi.responses import Response

from coverage_api import schemas
from coverage_api.context import ApiContext
from coverage_api.errors import ApiError, format_mib
from coverage_core.adapters.base import VerifierAdapter
from coverage_core.limits import DEFAULT_LIMITS
from coverage_core.profile import Profile
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.enums import UploadPurpose
from coverage_db.models import Container, RunSet
from coverage_db.operations import reject_upload
from coverage_db.storage import ObjectStore, unit_of_work
from coverage_db.uploads import (
    MAX_PENDING_UPLOADS,
    count_pending_uploads,
    create_pending_upload,
    get_pending_upload,
)
from sqlmodel import Session

MIB: Final = 1024 * 1024
CONTAINER_LIMIT: Final = DEFAULT_LIMITS.max_container_bytes  # 25 MiB (PRD section 8)
EVIDENCE_LIMIT: Final = 5 * MIB
PEM_LIMIT: Final = 64 * 1024
# Request bodies to the function stay below Vercel's 4.5 MB limit: containers and
# evidence go straight to storage; only the builder takes small files directly.
BUILD_FILES_LIMIT: Final = 3 * MIB
BUILD_BODY_LIMIT: Final = 4 * MIB
IMPORT_BODY_LIMIT: Final = 4 * MIB
LOCAL_UPLOAD_BODY_LIMIT: Final = CONTAINER_LIMIT + MIB  # local storage backend only
JSON_BODY_LIMIT: Final = 1 * MIB
DOWNLOAD_LIFETIME: Final = dt.timedelta(minutes=5)

CONTAINER_SUFFIXES: Final = (".aff4", ".aff4l", ".zip")


_DISPLAY_NAME = re.compile(r"[^\w .,()+\-]+", re.UNICODE)


def display_name(raw: str | None, fallback: str) -> str:
    """A display name with control and path characters removed (never used as a path)."""
    cleaned = _DISPLAY_NAME.sub("_", (raw or "").strip())[:120].strip(" ._")
    return cleaned or fallback


def base_name(filename: str | None) -> str:
    """The last path component of a client-supplied file name."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return name.strip()


def read_upload(upload: UploadFile, limit: int, what: str) -> bytes:
    """Read an uploaded part in memory, refusing anything over the limit."""
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(
            413,
            "upload_too_large",
            f"Upload failed: the {what} is larger than {format_mib(limit)}.",
        )
    return data


def adapters_for(context: ApiContext, keys: Sequence[str]) -> list[VerifierAdapter]:
    """The adapters for verifier keys, in the order given; unknown keys are refused."""
    available = context.adapters()
    unknown = [key for key in keys if key not in available]
    if unknown:
        raise ApiError(
            422,
            "unknown_verifier",
            f"Choosing verifiers failed: {', '.join(sorted(set(unknown)))} is not available.",
        )
    return [available[key] for key in dict.fromkeys(keys)]


def profile_of(
    run_set: RunSet | None,
    hash_algorithm: HashAlgorithm | None,
    signature_form: SignatureForm | None,
) -> Profile:
    """The requested profile, else the run set's first profile, else SHA-256 with CMS."""
    planned = (run_set.plan.get("profiles") if run_set else None) or []
    default = (
        Profile.from_dict(planned[0])
        if planned
        else Profile(HashAlgorithm.SHA256, SignatureForm.CMS)
    )
    return Profile(
        hash_algorithm or default.hash_algorithm, signature_form or default.signature_form
    )


def attachment(data: bytes, filename: str, media_type: str) -> Response:
    """A download response with a generated file name (never a user-supplied one)."""
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def container_filename(container_id: int, digest: str) -> str:
    return f"container-{container_id}-{digest[:12]}.aff4l"


def download_ticket(
    store: ObjectStore, key: str, file_name: str, content_type: str
) -> schemas.DownloadOut:
    """A signed URL for one download of an object the caller may read."""
    signed = store.signed_download(
        key, filename=file_name, content_type=content_type, expires_in=DOWNLOAD_LIFETIME
    )
    return schemas.DownloadOut(
        url=signed.url, method="GET", file_name=file_name, expires_at=signed.expires_at
    )


def container_download(store: ObjectStore, container: Container) -> schemas.DownloadOut:
    return download_ticket(
        store,
        container.storage_path,
        container_filename(container.id, container.digest),
        "application/zip",
    )


def issue_upload(
    db: Session,
    context: ApiContext,
    *,
    owner_id: int,
    purpose: UploadPurpose,
    max_bytes: int,
    content_type: str,
    display_name: str | None,
    now: dt.datetime,
    run_id: int | None = None,
) -> schemas.UploadTicketOut:
    """Record a pending upload and sign one upload URL for its new object key; commits."""
    if count_pending_uploads(db, owner_id, now) >= MAX_PENDING_UPLOADS:
        raise ApiError(
            409,
            "too_many_uploads",
            f"Starting the upload failed: {MAX_PENDING_UPLOADS} uploads are already open. "
            "Complete them or wait 15 minutes.",
        )
    pending = create_pending_upload(
        db,
        owner_id=owner_id,
        purpose=purpose,
        max_bytes=max_bytes,
        content_type=content_type,
        display_name=display_name,
        run_id=run_id,
        now=now,
    )
    signed = context.store.signed_upload(
        pending.object_key,
        content_type=content_type,
        max_bytes=max_bytes,
        expires_in=pending.expires_at - now,
    )
    db.commit()
    return schemas.UploadTicketOut(
        upload_id=pending.id,
        upload_url=signed.url,
        method="PUT",
        headers=signed.headers,
        max_bytes=max_bytes,
        expires_at=min(signed.expires_at, pending.expires_at),
    )


def discard_upload(
    db: Session,
    context: ApiContext,
    owner_id: int,
    upload_id: int,
    purpose: UploadPurpose,
    now: dt.datetime,
) -> None:
    """Forget a refused upload and delete its object (after a rolled-back attempt)."""
    with unit_of_work(db, context.store) as files:
        pending = get_pending_upload(db, owner_id, upload_id, purpose, now, for_update=True)
        if pending is not None:
            reject_upload(db, files, pending)

"""Local-only signed object upload and download endpoints.

Mounted only when `COVERAGE_STORAGE_BACKEND=local` (development, tests and the
Windows presentation). Production uses Supabase Storage signed URLs directly
so bytes never pass through the api function (ADR 0005).
"""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from coverage_api.errors import ApiError, format_mib, not_found
from coverage_api.routes.common import CONTAINER_LIMIT, LOCAL_UPLOAD_BODY_LIMIT, attachment
from coverage_api.security import Context
from coverage_db.storage import (
    InvalidSignature,
    LocalObjectStore,
    ObjectMissing,
    ObjectTooLarge,
)

router = APIRouter(prefix="/api/storage/local", include_in_schema=False)


def _local_store(context: Context) -> LocalObjectStore:
    if not isinstance(context.store, LocalObjectStore):
        raise not_found("Storage endpoint")
    return context.store


@router.put("/{token}", max_body_size=LOCAL_UPLOAD_BODY_LIMIT)
async def upload_local_object(token: str, request: Request, context: Context) -> Response:
    store = _local_store(context)
    try:
        grant = store.verify(token, "put", context.now())
    except InvalidSignature as error:
        raise ApiError(403, "invalid_storage_url", str(error)) from None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > grant.max_bytes:
            raise ApiError(
                413,
                "upload_too_large",
                f"Upload failed: the file is larger than {format_mib(grant.max_bytes)}.",
            )
        chunks.append(chunk)
    store.put(grant.key, b"".join(chunks), grant.content_type)
    return Response(status_code=200)


@router.get("/{token}")
def download_local_object(token: str, context: Context) -> Response:
    store = _local_store(context)
    try:
        grant = store.verify(token, "get", context.now())
    except InvalidSignature as error:
        raise ApiError(403, "invalid_storage_url", str(error)) from None
    try:
        data = store.get(grant.key, max_bytes=CONTAINER_LIMIT)
    except ObjectMissing:
        raise not_found("Object") from None
    except ObjectTooLarge:
        raise ApiError(
            413,
            "download_too_large",
            f"Downloading failed: the stored file is larger than {format_mib(CONTAINER_LIMIT)}.",
        ) from None
    return attachment(data, grant.filename or "download.bin", grant.content_type)

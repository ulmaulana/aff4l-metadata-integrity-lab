"""The local storage backend's signed URLs (development, tests, the Windows presentation).

`PUT` stores one object and `GET` reads one, each only with a token the api
signed for that object and operation, before it expires. Both answer 404
unless COVERAGE_STORAGE_BACKEND is `local`; with Supabase Storage the browser
uses Supabase's own signed URLs instead.
"""

from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter, Path, Request
from fastapi.responses import Response

from coverage_api.errors import ApiError, ErrorResponse, format_mib
from coverage_api.routes.common import LOCAL_UPLOAD_BODY_LIMIT, attachment
from coverage_api.security import Context
from coverage_db.storage import InvalidSignature, LocalGrant, LocalObjectStore, ObjectMissing

router = APIRouter(
    prefix="/api/storage/local",
    tags=["storage"],
    responses={
        403: {"model": ErrorResponse, "description": "Invalid or expired signed URL"},
        404: {"model": ErrorResponse, "description": "Not the local backend, or no object"},
        413: {"model": ErrorResponse, "description": "Larger than the signed URL allows"},
    },
)

Token = Annotated[str, Path(min_length=10, max_length=2048)]


def _grant(context: Context, token: str, operation: str) -> tuple[LocalObjectStore, LocalGrant]:
    store = context.store
    if not isinstance(store, LocalObjectStore):
        raise ApiError(404, "not_found", "Not found.")
    try:
        return store, store.verify(token, operation, context.now())
    except InvalidSignature:
        raise ApiError(
            403, "signed_url_invalid", "The signed URL is not valid or has expired."
        ) from None


@router.put(
    "/{token}",
    operation_id="putLocalObject",
    status_code=204,
    response_class=Response,
    max_body_size=LOCAL_UPLOAD_BODY_LIMIT,
)
async def put_local_object(token: Token, request: Request, context: Context) -> Response:
    """Upload one object to a local signed URL (the request body is the file)."""
    store, grant = _grant(context, token, "put")
    data = await request.body()
    if len(data) > grant.max_bytes:
        raise ApiError(
            413,
            "upload_too_large",
            f"Upload failed: the file is larger than {format_mib(grant.max_bytes)}.",
        )
    if await anyio.to_thread.run_sync(store.exists, grant.key):
        raise ApiError(409, "already_uploaded", "Upload failed: this URL was already used.")
    await anyio.to_thread.run_sync(store.put, grant.key, data, grant.content_type)
    return Response(status_code=204)


@router.get(
    "/{token}",
    operation_id="getLocalObject",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}, "description": "The file"}},
)
def get_local_object(token: Token, context: Context) -> Response:
    """Download one object from a local signed URL."""
    store, grant = _grant(context, token, "get")
    try:
        data = store.get(grant.key, max_bytes=LOCAL_UPLOAD_BODY_LIMIT)
    except ObjectMissing:
        raise ApiError(404, "not_found", "File not found.") from None
    return attachment(data, grant.filename or "download.bin", grant.content_type)

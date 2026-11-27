"""A shared run set, read-only by link (F8), with re-run for signed-in examiners.

The share token travels in the `token` query parameter, never in the path:
Caddy's access log redacts query strings and the API logs route templates
only, so tokens do not reach any log.

A re-run is allowed only when the link allows it and the examiner is signed
in. The new run is appended to the shared run set, attributed to the examiner
(`requested_by`) and counted against the examiner's quotas.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from coverage_api import run_set_reads, schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError
from coverage_api.routes.common import BINARY_RESPONSE
from coverage_api.routes.runs import adapter_for_run, verifier_of
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.views import run_out, run_set_out
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.accounts import lock_user
from coverage_db.audit import record_event
from coverage_db.enums import AuditAction
from coverage_db.operations import rerun
from coverage_db.runs import RunFilters, get_run_in_run_set
from coverage_db.sharing import SharedAccess, resolve_share_token
from coverage_db.storage import unit_of_work

router = APIRouter(prefix="/api/shared", tags=["shared"], responses=COMMON_RESPONSES)

TokenParam = Annotated[str, Query(min_length=20, max_length=128, description="Share token")]


def shared_access(token: TokenParam, db: DbSession) -> SharedAccess:
    access = resolve_share_token(db, token)
    if access is None:
        raise ApiError(
            404, "share_link_invalid", "This share link does not exist or has been revoked."
        )
    return access


Shared = Annotated[SharedAccess, Depends(shared_access)]


@router.get("/run-set", operation_id="getSharedRunSet", response_model=schemas.SharedRunSetOut)
def get_shared_run_set(access: Shared, db: DbSession) -> schemas.SharedRunSetOut:
    return schemas.SharedRunSetOut(
        read_only=True, allow_rerun=access.link.allow_rerun, run_set=run_set_out(db, access.run_set)
    )


@router.get("/matrix", operation_id="getSharedMatrix", response_model=schemas.MatrixOut)
def get_shared_matrix(
    access: Shared,
    db: DbSession,
    hash_algorithm: HashAlgorithm | None = None,
    signature_form: SignatureForm | None = None,
) -> schemas.MatrixOut:
    return run_set_reads.matrix(db, access.run_set, hash_algorithm, signature_form)


@router.get("/runs", operation_id="listSharedRuns", response_model=schemas.RunPage)
def list_shared_runs(
    access: Shared,
    db: DbSession,
    filters: Annotated[RunFilters, Depends(run_set_reads.run_filters)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.RunPage:
    return run_set_reads.runs_page(db, access.run_set, filters, limit, offset)


@router.get("/runs/{run_id}", operation_id="getSharedRun", response_model=schemas.RunDetailOut)
def get_shared_run(run_id: int, access: Shared, db: DbSession) -> schemas.RunDetailOut:
    return run_set_reads.run_detail(db, access.run_set, run_id)


@router.post(
    "/runs/{run_id}/rerun",
    operation_id="rerunSharedRun",
    response_model=schemas.RunOut,
    status_code=201,
)
def rerun_shared_run(
    run_id: int,
    principal: CurrentPrincipal,  # sign-in and CSRF are checked before the token
    access: Shared,
    db: DbSession,
    context: Context,
) -> schemas.RunOut:
    if not access.link.allow_rerun:
        raise ApiError(403, "rerun_not_allowed", "This share link does not allow re-runs.")
    row = get_run_in_run_set(db, access.run_set.id, run_id)
    if row is None:
        raise ApiError(404, "not_found", "Run not found.")
    adapter = adapter_for_run(context, row.verifier)
    now = context.now()
    lock_user(db, principal.user.id)
    with unit_of_work(db, context.storage):
        new_run = rerun(
            db,
            context.deferrer,
            run=row.run,
            requested_by_id=principal.user.id,
            adapter=adapter,
            now=now,
            quota=context.quotas,
        )
        record_event(
            db,
            AuditAction.RERUN,
            actor_id=principal.user.id,
            now=now,
            target_type="run",
            target_id=new_run.id,
            details={"rerun_of": row.run.id, "share_link": access.link.id},
        )
    return run_out(new_run, verifier_of(db, new_run))


def _audit_shared_export(db: DbSession, context: Context, access: SharedAccess, kind: str) -> None:
    record_event(
        db,
        AuditAction.EXPORT,
        actor_id=None,
        now=context.now(),
        target_type="run_set",
        target_id=access.run_set.id,
        details={"format": kind, "share_link": access.link.id},
    )
    db.commit()


@router.get(
    "/export.csv",
    operation_id="exportSharedRunSetCsv",
    response_class=Response,
    responses=run_set_reads.CSV_RESPONSE,
)
def export_shared_csv(access: Shared, db: DbSession, context: Context) -> Response:
    response = run_set_reads.export_csv(db, access.run_set)
    _audit_shared_export(db, context, access, "csv")
    return response


@router.get(
    "/export.json",
    operation_id="exportSharedRunSetJson",
    response_class=Response,
    responses=run_set_reads.JSON_EXPORT_RESPONSE,
)
def export_shared_json(access: Shared, db: DbSession, context: Context) -> Response:
    response = run_set_reads.export_json(db, access.run_set)
    _audit_shared_export(db, context, access, "json")
    return response


@router.get(
    "/containers/{container_id}/download",
    operation_id="downloadSharedContainer",
    response_class=Response,
    responses=BINARY_RESPONSE,
)
def download_shared_container(
    container_id: int, access: Shared, db: DbSession, context: Context
) -> Response:
    """A container used by a run of the shared run set (for manual verifiers)."""
    return run_set_reads.container_download(db, context.storage, access.run_set, container_id)

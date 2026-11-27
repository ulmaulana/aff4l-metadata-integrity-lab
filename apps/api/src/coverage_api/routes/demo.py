"""The public demonstration run set (F11), readable without signing in.

It is built from the bundled sample files by the worker under the built-in
system account and every response flags it as demonstration data.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from coverage_api import run_set_reads, schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError
from coverage_api.routes.common import BINARY_RESPONSE
from coverage_api.security import Context, DbSession
from coverage_api.views import run_set_out
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.models import RunSet
from coverage_db.runs import RunFilters
from coverage_db.sharing import latest_demo_run_set

router = APIRouter(prefix="/api/demo", tags=["demo"], responses=COMMON_RESPONSES)


def demo_run_set(db: DbSession) -> RunSet:
    run_set = latest_demo_run_set(db)
    if run_set is None:
        raise ApiError(
            404, "demo_unavailable", "The demonstration run set has not been prepared yet."
        )
    return run_set


Demo = Annotated[RunSet, Depends(demo_run_set)]


@router.get("", operation_id="getDemoRunSet", response_model=schemas.DemoRunSetOut)
def get_demo_run_set(run_set: Demo, db: DbSession) -> schemas.DemoRunSetOut:
    return schemas.DemoRunSetOut(
        demonstration=True,
        read_only=True,
        notice=schemas.DEMO_NOTICE,
        run_set=run_set_out(db, run_set),
    )


@router.get("/matrix", operation_id="getDemoMatrix", response_model=schemas.MatrixOut)
def get_demo_matrix(
    run_set: Demo,
    db: DbSession,
    hash_algorithm: HashAlgorithm | None = None,
    signature_form: SignatureForm | None = None,
) -> schemas.MatrixOut:
    return run_set_reads.matrix(db, run_set, hash_algorithm, signature_form)


@router.get("/runs", operation_id="listDemoRuns", response_model=schemas.RunPage)
def list_demo_runs(
    run_set: Demo,
    db: DbSession,
    filters: Annotated[RunFilters, Depends(run_set_reads.run_filters)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.RunPage:
    return run_set_reads.runs_page(db, run_set, filters, limit, offset)


@router.get("/runs/{run_id}", operation_id="getDemoRun", response_model=schemas.RunDetailOut)
def get_demo_run(run_id: int, run_set: Demo, db: DbSession) -> schemas.RunDetailOut:
    return run_set_reads.run_detail(db, run_set, run_id)


@router.get(
    "/export.csv",
    operation_id="exportDemoRunSetCsv",
    response_class=Response,
    responses=run_set_reads.CSV_RESPONSE,
)
def export_demo_csv(run_set: Demo, db: DbSession) -> Response:
    return run_set_reads.export_csv(db, run_set)


@router.get(
    "/export.json",
    operation_id="exportDemoRunSetJson",
    response_class=Response,
    responses=run_set_reads.JSON_EXPORT_RESPONSE,
)
def export_demo_json(run_set: Demo, db: DbSession) -> Response:
    return run_set_reads.export_json(db, run_set)


@router.get(
    "/containers/{container_id}/download",
    operation_id="downloadDemoContainer",
    response_class=Response,
    responses=BINARY_RESPONSE,
)
def download_demo_container(
    container_id: int, run_set: Demo, db: DbSession, context: Context
) -> Response:
    return run_set_reads.container_download(db, context.storage, run_set, container_id)

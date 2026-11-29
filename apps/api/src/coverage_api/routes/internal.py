"""Internal endpoints called by Supabase pg_cron (ADR 0006), never by a browser.

- `POST /api/internal/process` every minute: one batch over every queue.
- `POST /api/internal/maintenance` hourly: retention, account deletion (with
  the erasure ledger), expired sessions and uploads, orphan objects.

Both require `X-Coverage-Internal-Secret` equal to COVERAGE_INTERNAL_SECRET,
compared in constant time; they are disabled when the secret is unset. A user
session, even an admin's, is never accepted here.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request

from coverage_api import schemas
from coverage_api.errors import ApiError, ErrorResponse
from coverage_api.processing import run_batch
from coverage_api.security import Context, DbSession
from coverage_api.views import batch_out
from coverage_db.maintenance import run_maintenance
from coverage_db.tokens import tokens_equal

SECRET_HEADER: Final = "X-Coverage-Internal-Secret"  # noqa: S105  # a header name

router = APIRouter(
    prefix="/api/internal",
    tags=["internal"],
    responses={
        403: {"model": ErrorResponse, "description": "Missing or wrong internal secret"},
        404: {"model": ErrorResponse, "description": "Internal endpoints are disabled"},
    },
)


def internal_caller(request: Request, context: Context) -> None:
    configured = context.settings.internal_secret
    if configured is None:
        raise ApiError(404, "not_found", "Not found.")
    sent = request.headers.get(SECRET_HEADER, "")
    if not sent or not tokens_equal(sent, configured.get_secret_value()):
        raise ApiError(
            403, "internal_secret_invalid", "Request check failed: not an internal call."
        )


InternalCaller = Annotated[None, Depends(internal_caller)]


@router.post("/process", operation_id="processQueue", response_model=schemas.BatchOut)
def process_queue(caller: InternalCaller, context: Context) -> schemas.BatchOut:
    """Process queued runs of every user until the queue is empty or the budget is used."""
    report = run_batch(context, budget_seconds=context.settings.process_budget_seconds)
    return batch_out(report)


@router.post("/maintenance", operation_id="runMaintenance", response_model=schemas.MaintenanceOut)
def run_maintenance_route(
    caller: InternalCaller, db: DbSession, context: Context
) -> schemas.MaintenanceOut:
    report = run_maintenance(db, context.store, context.now(), context.ledger_key)
    return schemas.MaintenanceOut(
        expired_containers=report.expired_containers,
        deleted_accounts=report.deleted_accounts,
        expired_sessions=report.expired_sessions,
        expired_uploads=report.expired_uploads,
        orphan_objects=report.orphan_objects,
    )

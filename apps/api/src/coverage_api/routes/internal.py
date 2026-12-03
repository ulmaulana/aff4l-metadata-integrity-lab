"""Internal endpoints called by Supabase pg_cron (ADR 0006).

Authorized solely by `X-Coverage-Internal-Secret` (`COVERAGE_INTERNAL_SECRET`).
Never accepts a user session and exempt from Origin checks because callers are
server-to-server scheduled jobs, not browsers.
"""

from fastapi import APIRouter

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES
from coverage_api.processing import RunProcessor, process_batch
from coverage_api.security import Context, DbSession, InternalAuth
from coverage_api.views import batch_out, maintenance_out
from coverage_db.maintenance import run_maintenance

router = APIRouter(prefix="/api/internal", tags=["internal"], responses=COMMON_RESPONSES)


@router.post("/process", operation_id="processQueueBatch", response_model=schemas.BatchOut)
def process_queue_batch(_auth: InternalAuth, context: Context) -> schemas.BatchOut:
    """Process queued runs across all queues within the configured time budget."""
    processor = RunProcessor(
        engine=context.engine,
        store=context.store,
        deferrer=context.deferrer,
        adapters=context.adapters(),
        clock=context.clock,
    )
    report = process_batch(
        processor,
        context.queue_app_factory(),
        budget_seconds=context.settings.process_budget_seconds,
    )
    return batch_out(report)


@router.post("/maintenance", operation_id="runMaintenance", response_model=schemas.MaintenanceOut)
def run_maintenance_route(
    _auth: InternalAuth, db: DbSession, context: Context
) -> schemas.MaintenanceOut:
    """Run retention, deleted-account purge, session expiry and orphan sweep."""
    report = run_maintenance(db, context.store, context.now())
    return maintenance_out(report)

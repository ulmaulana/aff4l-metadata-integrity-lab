"""Queue processing in short batches, without a resident worker (ADR 0006).

`process_batch` is the one code path behind `POST /api/internal/process`
(Supabase pg_cron, every minute), `POST /api/run-sets/{id}/process` (an open
run set page), `POST /api/runs/process` (a user's standalone runs) and
`python -m coverage_api.manage process-loop` (local use). A page-triggered
batch (`page_batch`) runs at most once at a time per run set or per user,
under a transaction-scoped advisory try-lock; a second one returns at once.

1. Runs a batch lost (left `running` by a cut-off batch, or `queued` with a
   job that failed, vanished or hangs) are queued once more, or recorded as
   Error the second time (`coverage_db.runs.recover_stalled_runs`).
2. Procrastinate's worker processes `coverage.execute_run` jobs in its
   non-waiting mode (it stops when no job is ready), with LISTEN/NOTIFY off,
   on its own short-lived connections, and is stopped gracefully when the time
   budget is used up.
3. Each job claims its run only while fewer than five runs execute across the
   service (check and claim in one transaction); when all five slots are busy
   the job is deferred again a few seconds later and the batch moves on.
4. The run executes in-process with `coverage_core.runs.execute_run` (only
   the reference verifier runs in the service; manifests record
   `sandboxed: false`), and the manifest is stored with `finish_run`.

The worker runs on a fresh selector event loop in the calling thread, because
psycopg's async mode cannot use Windows' default Proactor loop and because the
batch must not share the server's loop.
"""

import asyncio
import datetime as dt
import logging
import selectors
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final

import procrastinate
from procrastinate.worker import Worker
from sqlalchemy import ColumnElement, Engine
from sqlmodel import Session, col

from coverage_api.context import ApiContext
from coverage_core.adapters.base import AdapterOutcome, VerifierAdapter
from coverage_core.limits import DEFAULT_LIMITS
from coverage_core.runs import RunManifest, build_manifest, execute_run
from coverage_db.enums import RunStatus
from coverage_db.models import Run
from coverage_db.queue import EXECUTE_RUN, BatchScope, RunDeferrer, batch_lock, parse_queue
from coverage_db.runs import (
    MAX_EXECUTING,
    ClaimedRun,
    ClaimStatus,
    claim_run,
    defer_again,
    ensure_verifier,
    finish_run,
    recover_stalled_runs,
    runs_in_service,
    status_counts,
)
from coverage_db.storage import ObjectStore, StorageError

logger = logging.getLogger("coverage_api.processing")

CONTAINER_LIMIT: Final = DEFAULT_LIMITS.max_container_bytes
BATCH_CONCURRENCY: Final = 2
PAGE_BUDGET_SECONDS: Final = 8.0
"""Time budget of a batch a page triggers (the request waits for it)."""
STALL_MARGIN: Final = dt.timedelta(minutes=2)
"""A run still `running` this long after the batch budget is considered cut off."""


@dataclass
class BatchReport:
    executed: int = 0
    deferred_busy: int = 0
    skipped: int = 0
    recovered: int = 0
    failed_after_cut_off: int = 0
    stopped_by_budget: bool = False
    duration_ms: int = 0
    queued_remaining: int = 0


@dataclass
class RunProcessor:
    """Executes claimed runs; shared by the jobs of one batch (they run in threads)."""

    engine: Engine
    store: ObjectStore
    deferrer: RunDeferrer
    adapters: Mapping[str, VerifierAdapter]
    clock: Callable[[], dt.datetime]
    max_executing: int = MAX_EXECUTING
    report: BatchReport = field(default_factory=BatchReport)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _count(self, attribute: str) -> None:
        with self._lock:
            setattr(self.report, attribute, getattr(self.report, attribute) + 1)

    def execute(self, run_id: int) -> None:
        with Session(self.engine, expire_on_commit=False) as session:
            outcome = claim_run(session, run_id, self.clock(), max_executing=self.max_executing)
            if outcome.status is ClaimStatus.BUSY:
                defer_again(session, self.deferrer, run_id)
                session.commit()
                self._count("deferred_busy")
                return
            session.commit()
        if outcome.run is None:
            self._count("skipped")
            return
        claimed = outcome.run
        manifest, verifier_id = self._manifest(claimed)
        with Session(self.engine, expire_on_commit=False) as session:
            finish_run(
                session, self.deferrer, run_id, manifest, self.clock(), verifier_id=verifier_id
            )
            session.commit()
        self._count("executed")
        logger.info(
            "run_executed",
            extra={"run_id": run_id, "result": str(manifest.result or manifest.baseline_verdict)},
        )

    def _manifest(self, claimed: ClaimedRun) -> tuple[RunManifest, int | None]:
        adapter = self.adapters.get(claimed.verifier_key)
        if adapter is None or not runs_in_service(adapter.key, adapter.mode):
            raise LookupError(f"{claimed.verifier_key} does not run in the service")
        verifier_id: int | None = None
        if adapter.version != claimed.verifier_version:
            with Session(self.engine, expire_on_commit=False) as session:
                verifier_id = ensure_verifier(session, adapter, self.clock()).id
                session.commit()
        try:
            data = self.store.get(claimed.mutated_container_key, max_bytes=CONTAINER_LIMIT)
        except StorageError as error:
            now = self.clock()
            failure = AdapterOutcome.failure(f"reading the mutated container failed: {error}")
            manifest = build_manifest(
                adapter,
                claimed.recipe,
                claimed.mutated_container_digest,
                claimed.profile,
                failure,
                started_at=now,
                finished_at=now,
            )
            return manifest, verifier_id
        return execute_run(adapter, claimed.recipe, data, claimed.profile), verifier_id


def _execute_job(context: procrastinate.JobContext, run_id: int) -> None:
    processor = context.additional_context["processor"]
    if not isinstance(processor, RunProcessor):  # pragma: no cover - set by process_batch
        raise TypeError("the batch did not provide a run processor")
    processor.execute(run_id)


def _selector_loop() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop(selectors.DefaultSelector())


def process_batch(
    processor: RunProcessor,
    queue_app: procrastinate.App,
    *,
    budget_seconds: float,
    queues: list[str] | None = None,
    concurrency: int = BATCH_CONCURRENCY,
) -> BatchReport:
    """Process queued runs until the queues are empty or the budget is used up.

    `queues=None` processes every queue (the internal endpoint); a run set page
    passes its own run set's queue only.
    """
    started = time.monotonic()
    now = processor.clock()
    with Session(processor.engine, expire_on_commit=False) as session:
        recovery = recover_stalled_runs(
            session,
            processor.deferrer,
            processor.adapters,
            now,
            stalled_after=dt.timedelta(seconds=budget_seconds) + STALL_MARGIN,
        )
        session.commit()
    processor.report.recovered = len(recovery.requeued)
    processor.report.failed_after_cut_off = len(recovery.failed)
    queue_app.task(name=EXECUTE_RUN, pass_context=True)(_execute_job)

    async def run() -> None:
        async with queue_app.open_async():
            worker = Worker(
                queue_app,
                queues=queues,
                name="coverage-batch",
                concurrency=concurrency,
                wait=False,
                listen_notify=False,
                delete_jobs="successful",
                additional_context={"processor": processor},
                install_signal_handlers=False,
            )

            def stop() -> None:
                processor.report.stopped_by_budget = True
                worker.stop()  # type: ignore[no-untyped-call]  # unannotated in 3.12

            handle = asyncio.get_running_loop().call_later(budget_seconds, stop)
            try:
                await worker.run()  # type: ignore[no-untyped-call]  # unannotated in 3.12
            finally:
                handle.cancel()

    asyncio.run(run(), loop_factory=_selector_loop)
    with Session(processor.engine) as session:
        processor.report.queued_remaining = sum(
            status_counts(session, _queued_scope(queues)).values()
        )
    processor.report.duration_ms = int((time.monotonic() - started) * 1000)
    logger.info(
        "batch_processed",
        extra={
            "executed": processor.report.executed,
            "deferred_busy": processor.report.deferred_busy,
            "recovered": processor.report.recovered,
            "queued_remaining": processor.report.queued_remaining,
            "duration_ms": processor.report.duration_ms,
        },
    )
    return processor.report


def _queued_scope(queues: list[str] | None) -> ColumnElement[bool]:
    """Queued runs of the given queues (all queued runs for None)."""
    queued = col(Run.status) == RunStatus.QUEUED
    if queues is None:
        return queued
    run_sets: list[int] = []
    users: list[int] = []
    for queue in queues:
        parsed = parse_queue(queue)
        if parsed is not None:
            (run_sets if parsed[0] == "run_set" else users).append(parsed[1])
    in_queues = col(Run.run_set_id).in_(run_sets) | (
        col(Run.run_set_id).is_(None) & col(Run.owner_id).in_(users)
    )
    return queued & in_queues


def run_batch(
    context: ApiContext, *, budget_seconds: float, queues: list[str] | None = None
) -> BatchReport:
    """One batch with the application's engine, store, queue and adapters."""
    processor = RunProcessor(
        engine=context.engine,
        store=context.store,
        deferrer=context.deferrer,
        adapters=context.adapters(),
        clock=context.clock,
    )
    return process_batch(
        processor, context.queue_app_factory(), budget_seconds=budget_seconds, queues=queues
    )


def page_batch(
    context: ApiContext, scope: BatchScope, ident: int, queue: str
) -> tuple[bool, BatchReport]:
    """One short batch of one queue for a page, unless one already runs for it.

    Returns (busy, report): busy is True, with an empty report, when another
    page batch of the same run set or user holds the lock.
    """
    budget = min(PAGE_BUDGET_SECONDS, context.settings.process_budget_seconds)
    with batch_lock(context.engine, scope, ident) as acquired:
        if not acquired:
            return True, BatchReport()
        return False, run_batch(context, budget_seconds=budget, queues=[queue])

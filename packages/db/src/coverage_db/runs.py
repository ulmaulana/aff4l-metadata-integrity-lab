"""Runs, verifiers and the run life cycle (PRD F6, F7; ADR 0006).

Automated runs of a verifier that runs in the service (the reference verifier):
`pending` (created) -> `queued` (deferred to `coverage.execute_run`, at most 20
per requester at once) -> `running` (claimed by a batch) -> `finished`.

- A manual verifier's run starts as `awaiting_manual` and finishes when its
  result is recorded.
- An automated verifier that does not run in the service (aff4-forensic)
  starts as `awaiting_import` and finishes when the CLI's manifest is imported.

At most 5 runs execute at once across the service: `claim_run` checks and
claims in one transaction, serialized by a transaction-scoped advisory lock.
`recover_stalled_runs` handles runs a batch lost: a run left `running` by a
batch that was cut off, or a `queued` run whose job failed, vanished or hangs
in `doing`, is queued again once, and the second time it ends as Error with
the reason.

An examiner's re-run (requested through a share link) belongs to the run set
but never becomes one of its matrix cells: `run_set_matrix` reads only runs
the owner requested.
"""

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final, cast

from sqlalchemy import ColumnElement, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased
from sqlmodel import Session, col, select

from coverage_core.adapters.base import AdapterHealth, AdapterOutcome, VerifierAdapter
from coverage_core.capability import CapabilityTable, Protection
from coverage_core.coverage import Matrix, RunCell, build_matrix
from coverage_core.mutations import Recipe
from coverage_core.profile import Profile
from coverage_core.results import Support
from coverage_core.runs import (
    ImportRejected,
    ImportTarget,
    RunManifest,
    accept_imported_manifest,
    build_manifest,
)
from coverage_db.enums import AdapterMode, MutationId, Result, RunStatus, Verdict
from coverage_db.models import Container, Mutation, Run, RunSet, Verifier
from coverage_db.paging import Page, clamp
from coverage_db.queue import RunDeferrer, queue_for
from coverage_db.quotas import DEFAULT_QUOTAS

IN_SERVICE_VERIFIERS: Final = frozenset({"reference"})
"""Verifiers the service executes itself (ADR 0006); others are manual or imported."""

MAX_EXECUTING: Final = 5
"""Runs executing at once across the whole service (PRD section 3)."""

MAX_ATTEMPTS: Final = 2
"""A run cut off by its batch is started once more, then recorded as Error."""

BUSY_RETRY: Final = dt.timedelta(seconds=5)
"""When five runs are executing, a job is deferred again after this delay."""

_CLAIM_LOCK: Final = 0x0C0F_E4A6
"""Key of the transaction-scoped advisory lock that serializes claims."""


@dataclass(frozen=True, slots=True)
class RunFilters:
    result: Result | None = None
    verifier: str | None = None
    catalog_id: MutationId | None = None
    run_set_id: int | None = None
    mutation_id: int | None = None
    status: RunStatus | None = None
    baseline_verdict: Verdict | None = None


@dataclass(frozen=True, slots=True)
class RunRow:
    run: Run
    verifier: Verifier


@dataclass(frozen=True, slots=True)
class ClaimedRun:
    """What a batch needs to execute one run."""

    run_id: int
    owner_id: int
    requested_by_id: int | None
    run_set_id: int | None
    verifier_key: str
    verifier_version: str
    profile: Profile
    catalog_id: MutationId
    recipe: Recipe
    mutated_container_key: str
    mutated_container_digest: str
    attempt: int


class ClaimStatus(StrEnum):
    CLAIMED = "claimed"
    BUSY = "busy"
    """Five runs are executing; the run stays queued."""
    NOT_QUEUED = "not_queued"
    """The run is gone or not queued (a duplicate or stale job)."""


@dataclass(frozen=True, slots=True)
class ClaimOutcome:
    status: ClaimStatus
    run: ClaimedRun | None = None


def runs_in_service(verifier_key: str, mode: AdapterMode) -> bool:
    return mode is AdapterMode.AUTOMATED and verifier_key in IN_SERVICE_VERIFIERS


def initial_status(verifier_key: str, mode: AdapterMode) -> RunStatus:
    if mode is AdapterMode.MANUAL:
        return RunStatus.AWAITING_MANUAL
    if verifier_key in IN_SERVICE_VERIFIERS:
        return RunStatus.PENDING
    return RunStatus.AWAITING_IMPORT


def ensure_verifier(session: Session, adapter: VerifierAdapter, now: dt.datetime) -> Verifier:
    """The verifier row for an adapter version, refreshed from its capability table."""
    table = adapter.capabilities
    values = {
        "key": adapter.key,
        "display_name": adapter.display_name,
        "version": adapter.version,
        "mode": adapter.mode,
        "capability_table": table.to_dict(),
        "confirmed": table.confirmed,
        "created_at": now,
        "updated_at": now,
    }
    statement = (
        pg_insert(Verifier)
        .values(**values)
        .on_conflict_do_update(
            index_elements=["key", "version"],
            set_={
                "display_name": values["display_name"],
                "mode": values["mode"],
                "capability_table": values["capability_table"],
                "confirmed": values["confirmed"],
                "updated_at": now,
            },
        )
        .returning(col(Verifier.id))
    )
    verifier_id = session.exec(statement).scalar_one()
    verifier = session.get(Verifier, verifier_id, populate_existing=True)
    if verifier is None:  # pragma: no cover - written in this transaction
        raise LookupError("verifier row disappeared")
    return verifier


def get_verifier(session: Session, verifier_id: int) -> Verifier | None:
    return session.get(Verifier, verifier_id)


def verifiers_by_id(session: Session, verifier_ids: Iterable[int]) -> dict[int, Verifier]:
    """Verifier rows (not user-owned) for a set of ids."""
    ids = sorted(set(verifier_ids))
    if not ids:
        return {}
    rows = session.exec(select(Verifier).where(col(Verifier.id).in_(ids))).all()
    return {row.id: row for row in rows}


def run_set_verifiers(session: Session, run_set_id: int) -> dict[str, tuple[str, str]]:
    """Display name and newest version of each verifier with runs in a run set, by key."""
    rows = session.exec(
        select(Verifier.key, Verifier.display_name, Verifier.version)
        .join(Run, col(Run.verifier_id) == col(Verifier.id))
        .where(Run.run_set_id == run_set_id)
        .distinct()
        .order_by(col(Verifier.key), col(Verifier.version))
    ).all()
    return {key: (name, version) for key, name, version in rows}


def create_run(
    session: Session,
    *,
    owner_id: int,
    requested_by_id: int,
    mutation: Mutation,
    verifier: Verifier,
    now: dt.datetime,
    run_set_id: int | None = None,
    rerun_of_id: int | None = None,
    share_link_id: int | None = None,
) -> Run:
    """A run of a mutation under the profile the mutation was prepared for."""
    if mutation.owner_id != owner_id:
        raise PermissionError("a run must use a mutation of its owner")
    run = Run(
        owner_id=owner_id,
        run_set_id=run_set_id,
        mutation_id=mutation.id,
        verifier_id=verifier.id,
        catalog_id=mutation.catalog_id,
        hash_algorithm=mutation.hash_algorithm,
        signature_form=mutation.signature_form,
        status=initial_status(verifier.key, verifier.mode),
        manual=verifier.mode is AdapterMode.MANUAL,
        requested_by_id=requested_by_id,
        rerun_of_id=rerun_of_id,
        share_link_id=share_link_id,
        created_at=now,
    )
    session.add(run)
    session.flush()
    return run


def run_profile(run: Run) -> Profile:
    return Profile(run.hash_algorithm, run.signature_form)


def get_run(
    session: Session, owner_id: int, run_id: int, *, for_update: bool = False
) -> Run | None:
    statement = select(Run).where(Run.owner_id == owner_id, Run.id == run_id)
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def link_rerun_exists(session: Session, run_id: int, share_link_id: int) -> bool:
    """Whether an examiner already re-ran this run through this share link."""
    found = session.exec(
        select(Run.id).where(Run.rerun_of_id == run_id, Run.share_link_id == share_link_id)
    ).first()
    return found is not None


def run_statuses(session: Session, run_ids: Iterable[int]) -> dict[int, RunStatus]:
    """The status of each run by id (the caller has checked access to the runs)."""
    ids = sorted(set(run_ids))
    if not ids:
        return {}
    rows = session.exec(select(Run.id, Run.status).where(col(Run.id).in_(ids))).all()
    return {int(run_id): RunStatus(status) for run_id, status in rows}


def get_run_in_run_set(session: Session, run_set_id: int, run_id: int) -> RunRow | None:
    """A run of a run set whose access the caller has already checked (share link, demo)."""
    row = session.exec(
        select(Run, Verifier)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .where(Run.id == run_id, Run.run_set_id == run_set_id)
    ).first()
    return None if row is None else RunRow(*row)


def _filter_conditions(filters: RunFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.result is not None:
        conditions.append(col(Run.result) == filters.result)
    if filters.verifier is not None:
        conditions.append(col(Verifier.key) == filters.verifier)
    if filters.catalog_id is not None:
        conditions.append(col(Run.catalog_id) == filters.catalog_id)
    if filters.run_set_id is not None:
        conditions.append(col(Run.run_set_id) == filters.run_set_id)
    if filters.mutation_id is not None:
        conditions.append(col(Run.mutation_id) == filters.mutation_id)
    if filters.status is not None:
        conditions.append(col(Run.status) == filters.status)
    if filters.baseline_verdict is not None:
        conditions.append(col(Run.baseline_verdict) == filters.baseline_verdict)
    return conditions


def _page(
    session: Session,
    scope: ColumnElement[bool],
    filters: RunFilters,
    limit: int | None,
    offset: int | None,
) -> Page[RunRow]:
    limit, offset = clamp(limit, offset)
    conditions = [scope, *_filter_conditions(filters)]
    total = session.exec(
        select(func.count())
        .select_from(Run)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .where(*conditions)
    ).one()
    rows = session.exec(
        select(Run, Verifier)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .where(*conditions)
        .order_by(col(Run.created_at).desc(), col(Run.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return Page([RunRow(run, verifier) for run, verifier in rows], int(total), limit, offset)


def list_runs(
    session: Session,
    owner_id: int,
    filters: RunFilters = RunFilters(),
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> Page[RunRow]:
    return _page(session, col(Run.owner_id) == owner_id, filters, limit, offset)


def list_run_set_runs(
    session: Session,
    run_set_id: int,
    filters: RunFilters = RunFilters(),
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> Page[RunRow]:
    """Runs of a run set whose access the caller has already checked."""
    return _page(session, col(Run.run_set_id) == run_set_id, filters, limit, offset)


def all_run_set_runs(session: Session, run_set_id: int) -> list[RunRow]:
    rows = session.exec(
        select(Run, Verifier)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .where(Run.run_set_id == run_set_id)
        .order_by(col(Run.id))
    ).all()
    return [RunRow(run, verifier) for run, verifier in rows]


def status_counts(session: Session, scope: ColumnElement[bool]) -> dict[RunStatus, int]:
    rows = session.exec(
        select(Run.status, func.count()).where(scope).group_by(col(Run.status))
    ).all()
    return {RunStatus(status): int(count) for status, count in rows}


def _defer(session: Session, defer: RunDeferrer, run: Run, delay: dt.timedelta | None) -> None:
    run.job_id = defer(session, run.id, queue=queue_for(run.run_set_id, run.owner_id), delay=delay)
    session.add(run)


def promote_pending_runs(
    session: Session,
    defer: RunDeferrer,
    requester_id: int,
    now: dt.datetime,
    *,
    limit: int = DEFAULT_QUOTAS.queued_jobs,
) -> list[int]:
    """Move the requester's oldest pending runs into the queue, up to the queue quota.

    Each run is deferred to `coverage.execute_run` inside this transaction.
    """
    active = session.exec(
        select(func.count())
        .select_from(Run)
        .where(
            Run.requested_by_id == requester_id,
            col(Run.status).in_((RunStatus.QUEUED, RunStatus.RUNNING)),
        )
    ).one()
    slots = limit - int(active)
    if slots <= 0:
        return []
    candidates = session.exec(
        select(Run)
        .where(Run.requested_by_id == requester_id, Run.status == RunStatus.PENDING)
        .order_by(col(Run.id))
        .limit(slots)
        .with_for_update(skip_locked=True)
    ).all()
    for run in candidates:
        run.status = RunStatus.QUEUED
        run.queued_at = now
        session.add(run)
        session.flush()
        _defer(session, defer, run, None)
    session.flush()
    return [run.id for run in candidates]


def executing_count(session: Session) -> int:
    return int(
        session.exec(
            select(func.count()).select_from(Run).where(Run.status == RunStatus.RUNNING)
        ).one()
    )


def claim_run(
    session: Session, run_id: int, now: dt.datetime, *, max_executing: int = MAX_EXECUTING
) -> ClaimOutcome:
    """Claim a queued run for execution while fewer than five runs execute; the caller commits.

    The check and the claim happen in this transaction under one
    transaction-scoped advisory lock, so concurrent batches cannot pass it
    together. The lock is released by the commit (it works through a
    transaction pooler, unlike a session lock).
    """
    session.connection().execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _CLAIM_LOCK})
    row = session.exec(
        select(Run, Mutation, Container, Verifier)
        .join(Mutation, col(Mutation.id) == col(Run.mutation_id))
        .join(Container, col(Container.id) == col(Mutation.mutated_container_id))
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .where(Run.id == run_id, Run.status == RunStatus.QUEUED)
        .with_for_update(of=col(Run.id))
    ).first()
    if row is None:
        return ClaimOutcome(ClaimStatus.NOT_QUEUED)
    if executing_count(session) >= max_executing:
        return ClaimOutcome(ClaimStatus.BUSY)
    run, mutation, mutated, verifier = row
    run.status = RunStatus.RUNNING
    run.started_at = now
    run.attempts += 1
    session.add(run)
    session.flush()
    return ClaimOutcome(
        ClaimStatus.CLAIMED,
        ClaimedRun(
            run_id=run.id,
            owner_id=run.owner_id,
            requested_by_id=run.requested_by_id,
            run_set_id=run.run_set_id,
            verifier_key=verifier.key,
            verifier_version=verifier.version,
            profile=run_profile(run),
            catalog_id=run.catalog_id,
            recipe=Recipe.from_dict(mutation.recipe),
            mutated_container_key=mutated.storage_path,
            mutated_container_digest=mutated.digest,
            attempt=run.attempts,
        ),
    )


def defer_again(
    session: Session, defer: RunDeferrer, run_id: int, delay: dt.timedelta = BUSY_RETRY
) -> bool:
    """Give a still-queued run a new job after a delay (all execution slots were busy)."""
    run = session.exec(
        select(Run).where(Run.id == run_id, Run.status == RunStatus.QUEUED).with_for_update()
    ).first()
    if run is None:
        return False
    _defer(session, defer, run, delay)
    session.flush()
    return True


def store_manifest(session: Session, run: Run, manifest: RunManifest, now: dt.datetime) -> None:
    """Record a run's manifest, result and baseline verdict; the run becomes finished."""
    run.manifest = manifest.to_dict()
    run.result = manifest.result
    run.baseline_verdict = manifest.baseline_verdict
    run.imported = manifest.imported
    run.status = RunStatus.FINISHED
    run.finished_at = now
    session.add(run)
    session.flush()


def finish_run(
    session: Session,
    defer: RunDeferrer,
    run_id: int,
    manifest: RunManifest,
    now: dt.datetime,
    *,
    verifier_id: int | None = None,
) -> bool:
    """Store the manifest of a running run, then refill the requester's queue slots.

    `verifier_id` re-points the run at the verifier version that actually ran,
    when the adapter was upgraded while the run waited in the queue.
    """
    run = session.exec(
        select(Run).where(Run.id == run_id, Run.status == RunStatus.RUNNING).with_for_update()
    ).first()
    if run is None:
        return False
    if verifier_id is not None:
        run.verifier_id = verifier_id
    store_manifest(session, run, manifest, now)
    if run.requested_by_id is not None:
        promote_pending_runs(session, defer, run.requested_by_id, now)
    return True


def _run_context(session: Session, run: Run) -> tuple[Recipe, str]:
    row = session.exec(
        select(Mutation, Container)
        .join(Container, col(Container.id) == col(Mutation.mutated_container_id))
        .where(Mutation.id == run.mutation_id, Mutation.owner_id == run.owner_id)
    ).one()
    mutation, mutated = row
    return Recipe.from_dict(mutation.recipe), mutated.digest


def error_manifest(
    session: Session,
    run: Run,
    adapter: VerifierAdapter,
    reason: str,
    now: dt.datetime,
) -> RunManifest:
    """An Error manifest for a run the service could not complete, with the reason."""
    recipe, mutated_digest = _run_context(session, run)
    return build_manifest(
        adapter,
        recipe,
        mutated_digest,
        run_profile(run),
        AdapterOutcome.failure(reason),
        started_at=run.started_at or now,
        finished_at=now,
    )


def recorded_adapter(verifier: Verifier) -> VerifierAdapter:
    """The verifier as its row recorded it, for an Error manifest when its adapter is gone.

    It never runs anything: it only names the verifier version and carries the
    capability table stored with the row, so the manifest is classified as any
    other run of that version would be.
    """
    stored = verifier.capability_table
    raw = stored.get("protections", {})
    protections = {
        protection: Support(str(raw.get(protection.value, Support.UNKNOWN.value)))
        for protection in Protection
    }
    table = CapabilityTable(
        verifier=verifier.key,
        display_name=verifier.display_name,
        version=verifier.version,
        mode=verifier.mode,
        confirmed=verifier.confirmed,
        source=str(stored.get("source", "")),
        protections=protections,
    )

    def capabilities(self: VerifierAdapter) -> CapabilityTable:
        return table

    def health(self: VerifierAdapter) -> AdapterHealth:
        return AdapterHealth(False, "the adapter of this verifier version is not registered")

    recorded = type(
        "RecordedVerifier",
        (VerifierAdapter,),
        {
            "key": verifier.key,
            "display_name": verifier.display_name,
            "version": verifier.version,
            "mode": verifier.mode,
            "capabilities": property(capabilities),
            "health": health,
        },
    )
    return cast(VerifierAdapter, recorded())


@dataclass
class Recovery:
    requeued: list[int] = field(default_factory=list)
    failed: list[int] = field(default_factory=list)


def _close_job(session: Session, job_id: int | None) -> None:
    """Mark a lost run's job failed with Procrastinate's own SQL function, if it is open."""
    if job_id is None:
        return
    status = (
        session.connection()
        .execute(text("SELECT status::text FROM procrastinate_jobs WHERE id = :id"), {"id": job_id})
        .scalar()
    )
    if status in {"todo", "doing"}:
        session.connection().execute(
            text("SELECT procrastinate_finish_job_v1(:id, 'failed', false)"), {"id": job_id}
        )


_LOST_QUEUED_RUNS = text(
    """
    SELECT r.id FROM run r
    LEFT JOIN procrastinate_jobs j ON j.id = r.job_id
    WHERE r.status = 'queued' AND (
        j.id IS NULL
        OR j.status IN ('succeeded', 'failed', 'cancelled', 'aborted')
        OR (
            j.status = 'doing'
            AND coalesce(
                (SELECT max(e.at) FROM procrastinate_events e
                 WHERE e.job_id = j.id AND e.type = 'started'),
                '-infinity'::timestamptz
            ) < :cutoff
        )
    )
    ORDER BY r.id
    """
)


def _give_up(
    session: Session,
    defer: RunDeferrer,
    run: Run,
    adapter: VerifierAdapter,
    reason: str,
    now: dt.datetime,
    recovery: Recovery,
) -> None:
    store_manifest(session, run, error_manifest(session, run, adapter, reason, now), now)
    if run.requested_by_id is not None:
        promote_pending_runs(session, defer, run.requested_by_id, now)  # frees the queue slot
    recovery.failed.append(run.id)


def recover_stalled_runs(
    session: Session,
    defer: RunDeferrer,
    adapters: Mapping[str, VerifierAdapter],
    now: dt.datetime,
    *,
    stalled_after: dt.timedelta,
) -> Recovery:
    """Runs a batch lost: queue each once more, then record Error with the reason.

    - `running` for longer than `stalled_after`: the batch was cut off.
    - `queued` with a job that failed, finished or vanished, or that has been
      `doing` for longer than `stalled_after`: the job ended before the run
      was claimed (for example a dropped connection).

    Every loss counts as an attempt; at MAX_ATTEMPTS the run is recorded as
    Error. A run whose verifier version has no registered adapter any more is
    recorded as Error at once. The caller commits.
    """
    recovery = Recovery()
    cutoff = now - stalled_after
    lost_queued = list(
        session.connection().execute(_LOST_QUEUED_RUNS, {"cutoff": cutoff}).scalars()
    )
    lost = session.exec(
        select(Run, Verifier)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .where(
            ((col(Run.status) == RunStatus.RUNNING) & (col(Run.started_at) < cutoff))
            | ((col(Run.status) == RunStatus.QUEUED) & col(Run.id).in_(lost_queued))
        )
        .order_by(col(Run.id))
        .with_for_update(of=col(Run.id), skip_locked=True)
    ).all()
    for run, verifier in lost:
        cut_off = run.status is RunStatus.RUNNING
        _close_job(session, run.job_id)
        adapter = adapters.get(verifier.key)
        if adapter is None:
            _give_up(
                session,
                defer,
                run,
                recorded_adapter(verifier),
                f"the verifier {verifier.display_name} {verifier.version} is no longer "
                "available in the service",
                now,
                recovery,
            )
            continue
        if not cut_off:
            run.attempts += 1  # a claim increments it; a lost job never reached the claim
        if run.attempts >= MAX_ATTEMPTS:
            reason = (
                f"the run was cut off {run.attempts} times before it finished "
                "(the processing batch ran out of time)"
                if cut_off
                else f"its queue job ended {run.attempts} times before the run started "
                "(for example a dropped database connection)"
            )
            _give_up(session, defer, run, adapter, reason, now, recovery)
            continue
        run.status = RunStatus.QUEUED
        run.started_at = None
        run.queued_at = now
        session.add(run)
        session.flush()
        _defer(session, defer, run, None)
        recovery.requeued.append(run.id)
    session.flush()
    return recovery


# --- runs made outside the service (ADR 0006) ----------------------------------------------


@dataclass(frozen=True, slots=True)
class ImportPlanItem:
    """One run the CLI should execute and import, with what it needs to replay it."""

    run_id: int
    verifier: str
    verifier_version: str
    profile: Profile
    recipe: dict[str, Any]
    source_digest: str
    mutated_digest: str


def import_plan(session: Session, run_set_id: int) -> list[ImportPlanItem]:
    """Every run of a run set waiting for an imported manifest (the caller checked access)."""
    rows = session.exec(
        select(Run, Verifier, Mutation, Container)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .join(Mutation, col(Mutation.id) == col(Run.mutation_id))
        .join(Container, col(Container.id) == col(Mutation.mutated_container_id))
        .where(Run.run_set_id == run_set_id, Run.status == RunStatus.AWAITING_IMPORT)
        .order_by(col(Run.id))
    ).all()
    return [
        ImportPlanItem(
            run_id=run.id,
            verifier=verifier.key,
            verifier_version=verifier.version,
            profile=run_profile(run),
            recipe=dict(mutation.recipe),
            source_digest=str(mutation.recipe["source_digest"]),
            mutated_digest=mutated.digest,
        )
        for run, verifier, mutation, mutated in rows
    ]


@dataclass(frozen=True, slots=True)
class ImportProblem:
    index: int
    reason: str


class ImportFailed(Exception):
    """At least one manifest was rejected; nothing was stored."""

    def __init__(self, problems: Sequence[ImportProblem]) -> None:
        super().__init__(f"{len(problems)} manifests rejected")
        self.problems = list(problems)


ImportKey = tuple[str, str, str, str, str]
"""(mutation, verifier, hash algorithm, signature form, recipe digest)."""


def _manifest_key(data: Mapping[str, Any]) -> ImportKey | None:
    profile = data.get("profile")
    if not isinstance(profile, Mapping):
        return None
    values = (
        data.get("mutation"),
        data.get("verifier"),
        profile.get("hash_algorithm"),
        profile.get("signature_form"),
        data.get("recipe_digest"),
    )
    if not all(isinstance(value, str) for value in values):
        return None
    return cast(ImportKey, tuple(str(value) for value in values))


def _canonical(data: Mapping[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def import_manifests(
    session: Session,
    run_set_id: int,
    manifests: Sequence[Mapping[str, Any]],
    adapters: Mapping[str, VerifierAdapter],
    now: dt.datetime,
) -> list[Run]:
    """Attach manifests made by the CLI to the run set's runs waiting for an import.

    A manifest is matched by (mutation, verifier, profile, recipe digest) and
    tried against every waiting run with that key, in run order, until
    coverage_core accepts it for one (recipe, source and mutated digests,
    profile, specification revision, a known verifier version); its result is
    computed again from the service's capability table. The order of the
    manifests does not matter, and a manifest sent twice in one request is
    refused. If any manifest is refused, nothing is stored and ImportFailed
    lists every reason. The caller commits.
    """
    waiting = session.exec(
        select(Run, Verifier, Mutation)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .join(Mutation, col(Mutation.id) == col(Run.mutation_id))
        .where(Run.run_set_id == run_set_id, Run.status == RunStatus.AWAITING_IMPORT)
        .order_by(col(Run.id))
        .with_for_update(of=col(Run.id))
    ).all()
    available: dict[ImportKey, list[Run]] = {}
    for run, verifier, mutation in waiting:
        run_key: ImportKey = (
            run.catalog_id.value,
            verifier.key,
            run.hash_algorithm.value,
            run.signature_form.value,
            mutation.recipe_digest,
        )
        available.setdefault(run_key, []).append(run)
    problems: list[ImportProblem] = []
    accepted: list[tuple[Run, RunManifest]] = []
    seen: dict[str, int] = {}
    for index, data in enumerate(manifests):
        key = _manifest_key(data)
        if key is None:
            problems.append(ImportProblem(index, "not a run manifest"))
            continue
        canonical = _canonical(data)
        if canonical in seen:
            problems.append(ImportProblem(index, f"the same manifest as number {seen[canonical]}"))
            continue
        seen[canonical] = index
        candidates = available.get(key, [])
        if not candidates:
            problems.append(
                ImportProblem(
                    index,
                    f"no run of {key[1]} for {key[0]} under {key[2]}/{key[3]} with this "
                    "recipe waits for an import",
                )
            )
            continue
        first_error: str | None = None
        for run in candidates:
            recipe, mutated_digest = _run_context(session, run)
            try:
                manifest = accept_imported_manifest(
                    data, ImportTarget(recipe, mutated_digest, run_profile(run)), adapters
                )
            except ImportRejected as error:
                first_error = first_error or str(error)
                continue
            candidates.remove(run)
            accepted.append((run, manifest))
            break
        else:
            problems.append(ImportProblem(index, first_error or "rejected"))
    if problems:
        raise ImportFailed(problems)
    for run, manifest in accepted:
        run.started_at = manifest.started_at
        store_manifest(session, run, manifest, now)
    return [run for run, _ in accepted]


# --- coverage matrix and export -------------------------------------------------------------


def run_cell(run: Run, verifier: Verifier, source_digest: str) -> RunCell:
    manifest: dict[str, Any] = run.manifest or {}
    return RunCell(
        mutation=run.catalog_id,
        verifier=verifier.key,
        profile=run_profile(run),
        source_digest=source_digest,
        run_id=str(run.id),
        result=run.result,
        baseline_verdict=run.baseline_verdict,
        manual=run.manual,
        capability_confirmed=bool(manifest.get("capability_confirmed", verifier.confirmed)),
        finished_at=run.finished_at,
        imported=run.imported,
    )


def matrix_columns(run_set: RunSet, rows: Iterable[RunRow]) -> list[str]:
    """Verifier keys in plan order, then any other verifier that has a run in the set."""
    planned = [str(item["key"]) for item in run_set.plan.get("verifiers", [])]
    extra = [row.verifier.key for row in rows]
    return list(dict.fromkeys([*planned, *extra]))


def run_set_matrix(session: Session, run_set: RunSet, profile: Profile) -> Matrix:
    """The coverage matrix of one run set under one profile (cells of this run set only).

    Only runs the owner requested become cells: an examiner's re-run is listed
    with the run set but never replaces a cell or its baseline.

    Raises coverage_core.coverage.MixedSourcesError if the profile's runs come
    from more than one source container, which run set creation prevents.
    """
    source = aliased(Container)
    rows = session.exec(
        select(Run, Verifier, source.digest)
        .join(Verifier, col(Verifier.id) == col(Run.verifier_id))
        .join(Mutation, col(Mutation.id) == col(Run.mutation_id))
        .join(source, col(source.id) == col(Mutation.source_container_id))
        .where(Run.run_set_id == run_set.id, col(Run.requested_by_id) == run_set.owner_id)
        .order_by(col(Run.id))
    ).all()
    cells = [run_cell(run, verifier, digest) for run, verifier, digest in rows]
    columns = matrix_columns(run_set, [RunRow(run, verifier) for run, verifier, _ in rows])
    return build_matrix(cells, columns, profile)


def export_manifests(rows: Sequence[RunRow]) -> list[tuple[str, RunManifest]]:
    """Finished runs with their manifests, in run order, for to_csv and to_json."""
    return [
        (str(row.run.id), RunManifest.from_dict(row.run.manifest))
        for row in rows
        if row.run.manifest is not None
    ]

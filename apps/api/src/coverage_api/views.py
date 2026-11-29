"""Mapping database rows and coverage_core results to response models."""

from collections.abc import Mapping
from typing import Any

from sqlmodel import Session, col

from coverage_api import schemas
from coverage_api.processing import BatchReport
from coverage_core.coverage import Matrix
from coverage_core.diff import DiffLine, HashImpact, MemberChange
from coverage_core.digests import bits
from coverage_core.inspector import Inspection, MemberRole
from coverage_core.mutations import CATALOG
from coverage_core.verifier import VerificationReport
from coverage_db.admin import QueueStatus
from coverage_db.containers import get_attachment
from coverage_db.enums import RunStatus
from coverage_db.models import (
    AuditEvent,
    Container,
    Mutation,
    Run,
    RunSet,
    ShareLink,
    User,
    Verifier,
)
from coverage_db.quotas import QuotaLimits, Usage
from coverage_db.runs import RunRow, status_counts, verifiers_by_id


def user_out(user: User) -> schemas.UserOut:
    return schemas.UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        is_admin=user.is_admin,
        suspended=user.suspended_at is not None,
        created_at=user.created_at,
    )


def usage_out(usage: Usage, limits: QuotaLimits) -> schemas.UsageOut:
    return schemas.UsageOut(
        storage_bytes=usage.storage_bytes,
        storage_reserved_bytes=usage.reserved_bytes,
        storage_bytes_limit=limits.storage_bytes,
        runs_today=usage.runs_today,
        runs_per_day_limit=limits.runs_per_day,
        queued_jobs=usage.queued_jobs,
        queued_jobs_limit=limits.queued_jobs,
        pending_runs=usage.pending_runs,
    )


def container_out(container: Container) -> schemas.ContainerOut:
    summary = (
        schemas.BuildSummaryOut.model_validate(container.build_summary)
        if container.build_summary
        else None
    )
    return schemas.ContainerOut(
        id=container.id,
        display_name=container.display_name,
        digest=container.digest,
        size=container.size,
        origin=container.origin,
        signature_form=container.signature_form,
        build_summary=summary,
        created_at=container.created_at,
        expires_at=container.expires_at,
    )


def inspection_out(inspection: Inspection) -> schemas.InspectionOut:
    return schemas.InspectionOut.model_validate(inspection.to_dict())


def verification_out(report: VerificationReport) -> schemas.VerificationOut:
    return schemas.VerificationOut(
        valid=report.valid,
        verifier="reference",
        verifier_version=str(report.to_dict()["verifier_version"]),
        spec_revision=str(report.to_dict()["spec_revision"]),
        volume_arn=report.volume_arn,
        signature_forms=list(report.signature_forms),
        checks=[
            schemas.CheckOut(
                kind=check.kind,
                member=check.member,
                outcome=check.outcome,
                label=check.outcome.label,
                detail=check.detail,
                algorithm=check.algorithm,
                recorded=check.recorded,
                computed=check.computed,
                signature_form=check.signature_form,
            )
            for check in report.checks
        ],
        notes=list(report.notes),
        verified_at=report.verified_at,
        openssl_version=report.openssl_version,
    )


def mutation_out(mutation: Mutation) -> schemas.MutationOut:
    return schemas.MutationOut(
        id=mutation.id,
        catalog_id=mutation.catalog_id,
        title=CATALOG[mutation.catalog_id].title,
        source_container_id=mutation.source_container_id,
        mutated_container_id=mutation.mutated_container_id,
        profile=schemas.ProfileOut(
            hash_algorithm=mutation.hash_algorithm, signature_form=mutation.signature_form
        ),
        recipe=mutation.recipe,
        recipe_digest=mutation.recipe_digest,
        changed_members=list(mutation.changed_members),
        created_at=mutation.created_at,
    )


def member_change_out(
    change: MemberChange, source: Inspection, mutated: Inspection
) -> schemas.MemberChangeOut:
    """A compared member with its role from the mutated container (else the source)."""
    described = {member.name: member for member in source.members}
    described.update({member.name: member for member in mutated.members})
    info = described.get(change.name)
    return schemas.MemberChangeOut.model_validate(
        {
            **change.to_dict(),
            "role": info.role if info else MemberRole.OTHER,
            "turtle": info.turtle if info else False,
        }
    )


def diff_line_out(line: DiffLine) -> schemas.DiffLineOut:
    return schemas.DiffLineOut.model_validate(line.to_dict())


def hash_impact_out(impact: HashImpact) -> schemas.HashImpactOut:
    comparison = impact.comparison
    return schemas.HashImpactOut(
        member=impact.member,
        recorded_in=impact.recorded_in,
        algorithm=impact.algorithm,
        recorded=impact.recorded,
        recomputed=impact.recomputed,
        match=impact.match,
        recorded_bits=_bits(impact.recorded),
        recomputed_bits=_bits(impact.recomputed) if impact.recomputed else None,
        differing_bits=None if comparison is None else list(comparison.differing),
        differing_count=None if comparison is None else comparison.differing_count,
    )


def _bits(hex_digest: str) -> list[int]:
    try:
        return bits(hex_digest)
    except ValueError:
        return []  # a recorded value that is not hex has no bit pattern to draw


def verifier_ref(verifier: Verifier) -> schemas.VerifierRefOut:
    return schemas.VerifierRefOut(
        key=verifier.key,
        display_name=verifier.display_name,
        version=verifier.version,
        mode=verifier.mode,
    )


def run_out(run: Run, verifier: Verifier) -> schemas.RunOut:
    manifest: dict[str, Any] = run.manifest or {}
    return schemas.RunOut(
        id=run.id,
        run_set_id=run.run_set_id,
        mutation_id=run.mutation_id,
        catalog_id=run.catalog_id,
        verifier=verifier_ref(verifier),
        profile=schemas.ProfileOut(
            hash_algorithm=run.hash_algorithm, signature_form=run.signature_form
        ),
        status=run.status,
        manual=run.manual,
        imported=run.imported,
        sandboxed=bool(manifest["sandboxed"]) if "sandboxed" in manifest else None,
        result=run.result,
        baseline_verdict=run.baseline_verdict,
        capability_confirmed=bool(manifest.get("capability_confirmed", verifier.confirmed)),
        requested_by_owner=run.requested_by_id == run.owner_id,
        rerun_of_id=run.rerun_of_id,
        created_at=run.created_at,
        queued_at=run.queued_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def run_row_out(row: RunRow) -> schemas.RunOut:
    return run_out(row.run, row.verifier)


def runs_out(session: Session, runs: list[Run]) -> list[schemas.RunOut]:
    verifiers = verifiers_by_id(session, [run.verifier_id for run in runs])
    return [run_out(run, verifiers[run.verifier_id]) for run in runs]


def run_detail_out(session: Session, run: Run, verifier: Verifier) -> schemas.RunDetailOut:
    base = run_out(run, verifier)
    attachment = get_attachment(session, run.id)
    return schemas.RunDetailOut(
        **base.model_dump(),
        manifest=schemas.ManifestOut.model_validate(run.manifest) if run.manifest else None,
        attachment=None
        if attachment is None
        else schemas.AttachmentOut(
            sha256=attachment.sha256,
            size=attachment.size,
            content_type=attachment.content_type,
            created_at=attachment.created_at,
        ),
    )


def run_set_out(session: Session, run_set: RunSet) -> schemas.RunSetOut:
    counts = status_counts(session, col(Run.run_set_id) == run_set.id)
    plan = run_set.plan or {}
    return schemas.RunSetOut(
        id=run_set.id,
        name=run_set.name,
        is_demo=run_set.is_demo,
        created_at=run_set.created_at,
        plan=schemas.PlanOut.model_validate(
            {
                "sources": plan.get("sources", []),
                "profiles": plan.get("profiles", []),
                "mutations": plan.get("mutations", []),
                "verifiers": plan.get("verifiers", []),
                "skipped": plan.get("skipped", []),
            }
        ),
        run_count=sum(counts.values()),
        status_counts=counts,
    )


def matrix_out(
    run_set: RunSet,
    matrix: Matrix,
    verifiers: dict[str, tuple[str, str]],
    statuses: Mapping[int, RunStatus],
) -> schemas.MatrixOut:
    """`verifiers` maps each verifier key to its display name and version, `statuses`
    each cell's run id to the run's status."""
    planned = {str(item["key"]): str(item["version"]) for item in run_set.plan.get("verifiers", [])}
    return schemas.MatrixOut(
        run_set_id=run_set.id,
        profile=schemas.ProfileOut(
            hash_algorithm=matrix.profile.hash_algorithm,
            signature_form=matrix.profile.signature_form,
        ),
        source_digest=matrix.source_digest,
        rows=list(matrix.rows),
        columns=[
            schemas.MatrixColumnOut(
                key=key,
                display_name=verifiers.get(key, (key, ""))[0],
                version=verifiers[key][1] if key in verifiers else planned.get(key),
            )
            for key in matrix.columns
        ],
        cells=[
            schemas.MatrixCellOut(
                mutation=cell.mutation,
                verifier=cell.verifier,
                status=statuses.get(int(cell.run_id)) if cell.run_id else None,
                source_digest=cell.source_digest,
                imported=cell.imported,
                run_id=int(cell.run_id) if cell.run_id else None,
                result=cell.result,
                baseline_verdict=cell.baseline_verdict,
                manual=cell.manual,
                capability_confirmed=cell.capability_confirmed,
                finished_at=cell.finished_at,
            )
            for cell in matrix.cells.values()
        ],
        column_summaries=[
            schemas.ColumnSummaryOut.model_validate(summary.to_dict())
            for summary in matrix.column_summaries
        ],
        row_summaries=[
            schemas.RowSummaryOut.model_validate(summary.to_dict())
            for summary in matrix.row_summaries
        ],
        detected_total=matrix.detected_total,
        supported_total=matrix.supported_total,
    )


def share_link_out(link: ShareLink) -> schemas.ShareLinkOut:
    return schemas.ShareLinkOut(
        id=link.id,
        run_set_id=link.run_set_id,
        allow_rerun=link.allow_rerun,
        active=link.revoked_at is None,
        created_at=link.created_at,
        revoked_at=link.revoked_at,
    )


def queue_status_out(status: QueueStatus) -> schemas.QueueStatusOut:
    return schemas.QueueStatusOut(
        jobs=[
            schemas.QueueCountOut(queue=item.queue, status=item.status, count=item.count)
            for item in status.jobs
        ],
        live_workers=status.live_workers,
        oldest_waiting_at=status.oldest_waiting_at,
        run_statuses=status.run_statuses,
        failures=[
            schemas.FailedJobOut(
                job_id=item.job_id,
                queue=item.queue,
                task_name=item.task_name,
                run_id=item.run_id,
                attempts=item.attempts,
                failed_at=item.failed_at,
            )
            for item in status.failures
        ],
    )


def audit_event_out(event: AuditEvent, usernames: Mapping[int, str]) -> schemas.AuditEventOut:
    """`usernames` maps actor ids to usernames (coverage_db.accounts.usernames_by_id)."""
    return schemas.AuditEventOut(
        id=event.id,
        actor_id=event.actor_id,
        actor_username=None if event.actor_id is None else usernames.get(event.actor_id),
        action=event.action,
        target_type=event.target_type,
        target_id=event.target_id,
        details=event.details,
        created_at=event.created_at,
    )


def batch_out(report: BatchReport) -> schemas.BatchOut:
    return schemas.BatchOut(
        executed=report.executed,
        deferred_busy=report.deferred_busy,
        skipped=report.skipped,
        recovered=report.recovered,
        failed_after_cut_off=report.failed_after_cut_off,
        stopped_by_budget=report.stopped_by_budget,
        duration_ms=report.duration_ms,
        queued_remaining=report.queued_remaining,
    )

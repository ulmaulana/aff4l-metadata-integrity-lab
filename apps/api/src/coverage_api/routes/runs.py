"""Runs (F7) and manual verifier results (F6).

A manual result is the verdict the owner observed, the tool version, a note
and optionally a screenshot or log (PNG, JPEG or plain text, at most 5 MB).
The evidence file goes straight to storage like a container upload:

1. `POST /api/runs/{run_id}/evidence-uploads` -> a signed upload URL;
2. the browser uploads the file to it;
3. `POST /api/runs/{run_id}/manual-result` with `evidence_upload_id`; the api
   copies the object to a fresh key, checks the copy's type by content, and
   records the result with the file's SHA-256.

Only the owner records manual results, uploads evidence and downloads it here.
An examiner reads a shared run set, including its evidence, only through an
active share link (routes/shared.py). Manual results are marked as manually
recorded in every manifest.
"""

import datetime as dt
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Query, Response

from coverage_api import schemas
from coverage_api.context import ApiContext
from coverage_api.errors import COMMON_RESPONSES, ApiError, not_found
from coverage_api.processing import page_batch
from coverage_api.routes.common import (
    EVIDENCE_LIMIT,
    JSON_BODY_LIMIT,
    base_name,
    discard_upload,
    download_ticket,
    issue_upload,
)
from coverage_api.run_set_reads import run_filters
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.views import batch_out, run_detail_out, run_out, run_row_out
from coverage_core.adapters.base import ManualAdapter, VerifierAdapter
from coverage_db.accounts import lock_user
from coverage_db.audit import record_event
from coverage_db.containers import get_attachment
from coverage_db.enums import AuditAction, RunStatus, UploadPurpose
from coverage_db.models import Run, RunAttachment, Verifier
from coverage_db.operations import ManualEvidence, copy_evidence, record_manual_result, rerun
from coverage_db.queue import BatchScope, queue_for
from coverage_db.runs import RunFilters, get_run, get_verifier, list_runs
from coverage_db.storage import Files, ObjectMissing, ObjectStore, ObjectTooLarge, unit_of_work
from coverage_db.uploads import get_pending_upload

router = APIRouter(prefix="/api/runs", tags=["runs"], responses=COMMON_RESPONSES)

EVIDENCE_TYPES: Final = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "text/plain": b"",
}
EVIDENCE_EXTENSIONS: Final = {"image/png": "png", "image/jpeg": "jpg", "text/plain": "txt"}
UNSUPPORTED_EVIDENCE: Final = (
    "Recording the result failed: attach a PNG or JPEG screenshot or a plain text log."
)


class _EvidenceRefused(Exception):
    """The uploaded evidence is not what it claims to be (raised inside the transaction)."""


def verifier_of(db: DbSession, run: Run) -> Verifier:
    verifier = get_verifier(db, run.verifier_id)
    if verifier is None:  # pragma: no cover - the foreign key forbids it
        raise not_found("Verifier")
    return verifier


def adapter_for_run(context: ApiContext, verifier: Verifier) -> VerifierAdapter:
    adapter = context.adapters().get(verifier.key)
    if adapter is None:
        raise ApiError(
            409,
            "verifier_unavailable",
            f"Re-run failed: the verifier {verifier.display_name} is no longer available.",
        )
    return adapter


def evidence_is_valid(data: bytes, content_type: str) -> bool:
    """The declared type is allowed and the content matches it."""
    magic = EVIDENCE_TYPES.get(content_type)
    if magic is None or not data or not data.startswith(magic):
        return False
    if content_type == "text/plain":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return "\x00" not in text
    return True


def attachment_ticket(
    store: ObjectStore, run_id: int, stored: RunAttachment
) -> schemas.DownloadOut:
    """A signed URL for the screenshot or log of a manual run, under a generated name."""
    extension = EVIDENCE_EXTENSIONS.get(stored.content_type, "bin")
    return download_ticket(
        store, stored.storage_path, f"run-{run_id}-evidence.{extension}", stored.content_type
    )


def _manual_run(
    db: DbSession, context: ApiContext, principal: CurrentPrincipal, run_id: int
) -> tuple[Run, Verifier, ManualAdapter]:
    """A run of the caller's that waits for a manual result."""
    run = get_run(db, principal.user.id, run_id, for_update=True)
    if run is None:
        raise not_found("Run")
    verifier = verifier_of(db, run)
    adapter = context.adapters().get(verifier.key)
    if not isinstance(adapter, ManualAdapter):
        raise ApiError(
            409, "run_state", "Recording the result failed: this run is not a manual run."
        )
    if run.status is not RunStatus.AWAITING_MANUAL:
        raise ApiError(409, "run_state", "This run is not waiting for a manual result.")
    return run, verifier, adapter


@router.get("", operation_id="listRuns", response_model=schemas.RunPage)
def list_runs_route(
    principal: CurrentPrincipal,
    db: DbSession,
    filters: Annotated[RunFilters, Depends(run_filters)],
    run_set_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.RunPage:
    """The account's runs, newest first, filtered by result, baseline verdict, verifier,
    mutation, status or run set."""
    scoped = RunFilters(
        result=filters.result,
        verifier=filters.verifier,
        catalog_id=filters.catalog_id,
        mutation_id=filters.mutation_id,
        status=filters.status,
        baseline_verdict=filters.baseline_verdict,
        run_set_id=run_set_id,
    )
    page = list_runs(db, principal.user.id, scoped, limit=limit, offset=offset)
    return schemas.RunPage(
        items=[run_row_out(row) for row in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/process",
    operation_id="processRuns",
    response_model=schemas.RunsProcessOut,
    responses={202: {"model": schemas.RunsProcessOut, "description": "A batch already runs"}},
)
def process_runs(
    response: Response, principal: CurrentPrincipal, context: Context
) -> schemas.RunsProcessOut:
    """Process the caller's queued runs of standalone mutations now, in one short batch.

    Runs of run sets are processed from their run set page. One such batch runs
    per account at a time: while one runs, the answer is 202 with `busy` true
    and nothing is started.
    """
    owner_id = principal.user.id
    busy, report = page_batch(context, BatchScope.USER, owner_id, queue_for(None, owner_id))
    if busy:
        response.status_code = 202
    return schemas.RunsProcessOut(busy=busy, batch=batch_out(report))


@router.get("/{run_id}", operation_id="getRun", response_model=schemas.RunDetailOut)
def get_run_route(run_id: int, principal: CurrentPrincipal, db: DbSession) -> schemas.RunDetailOut:
    run = get_run(db, principal.user.id, run_id)
    if run is None:
        raise not_found("Run")
    return run_detail_out(db, run, verifier_of(db, run))


@router.post(
    "/{run_id}/rerun", operation_id="rerunRun", response_model=schemas.RunOut, status_code=201
)
def rerun_run(
    run_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.RunOut:
    """Run the same mutation with the same verifier again, in the same run set."""
    run = get_run(db, principal.user.id, run_id)
    if run is None:
        raise not_found("Run")
    adapter = adapter_for_run(context, verifier_of(db, run))
    now = context.now()
    lock_user(db, principal.user.id)
    with unit_of_work(db, context.store):
        new_run = rerun(
            db,
            context.deferrer,
            run=run,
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
            details={"rerun_of": run.id},
        )
    return run_out(new_run, verifier_of(db, new_run))


@router.post(
    "/{run_id}/evidence-uploads",
    operation_id="startEvidenceUpload",
    response_model=schemas.UploadTicketOut,
    status_code=201,
    max_body_size=JSON_BODY_LIMIT,
)
def start_evidence_upload(
    run_id: int,
    body: schemas.EvidenceUploadStart,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.UploadTicketOut:
    """A signed URL to upload the screenshot or log of a manual run (at most 5 MB)."""
    if body.size > EVIDENCE_LIMIT:
        raise ApiError(
            413, "upload_too_large", "Upload failed: the screenshot or log is larger than 5.0 MB."
        )
    now = context.now()
    lock_user(db, principal.user.id)
    run, _, _ = _manual_run(db, context, principal, run_id)
    return issue_upload(
        db,
        context,
        owner_id=principal.user.id,
        purpose=UploadPurpose.EVIDENCE,
        max_bytes=EVIDENCE_LIMIT,
        content_type=body.content_type,
        display_name=base_name(body.file_name),
        run_id=run.id,
        now=now,
    )


def _load_evidence(
    db: DbSession,
    files: Files,
    owner_id: int,
    upload_id: int,
    run: Run,
    now: dt.datetime,
) -> ManualEvidence:
    """The uploaded evidence, read from a fresh copy that no signed URL can write."""
    pending = get_pending_upload(
        db, owner_id, upload_id, UploadPurpose.EVIDENCE, now, for_update=True
    )
    if pending is None or pending.run_id != run.id:
        raise not_found("Evidence upload")
    try:
        key = copy_evidence(files, pending)
    except ObjectMissing:
        raise ApiError(
            409,
            "upload_missing",
            "Recording the result failed: the screenshot or log has not arrived in storage yet.",
        ) from None
    try:
        data = files.store.get(key, max_bytes=EVIDENCE_LIMIT)
    except ObjectTooLarge:
        data = b""
    if not evidence_is_valid(data, pending.content_type):
        raise _EvidenceRefused
    return ManualEvidence(
        data=data, content_type=pending.content_type, upload=pending, stored_key=key
    )


@router.post(
    "/{run_id}/manual-result",
    operation_id="recordManualResult",
    response_model=schemas.RunDetailOut,
    max_body_size=JSON_BODY_LIMIT,
)
def record_manual_result_route(
    run_id: int,
    body: schemas.ManualResultIn,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.RunDetailOut:
    """Record what the owner saw in a manual verifier for this run."""
    owner_id = principal.user.id
    now = context.now()
    lock_user(db, owner_id)  # the account row first, then the run row
    run, verifier, adapter = _manual_run(db, context, principal, run_id)
    try:
        with unit_of_work(db, context.store) as files:
            evidence = (
                _load_evidence(db, files, owner_id, body.evidence_upload_id, run, now)
                if body.evidence_upload_id is not None
                else None
            )
            record_manual_result(
                db,
                files,
                run=run,
                recorder_id=owner_id,
                adapter=adapter,
                verdict=body.verdict,
                tool_version=body.tool_version.strip(),
                note=body.note,
                evidence=evidence,
                now=now,
                quota=None if evidence is None else context.quotas,
            )
            record_event(
                db,
                AuditAction.MANUAL_RESULT,
                actor_id=owner_id,
                now=now,
                target_type="run",
                target_id=run.id,
                details={"verdict": body.verdict.value, "evidence": evidence is not None},
            )
    except _EvidenceRefused:
        if body.evidence_upload_id is not None:  # always set when evidence was refused
            discard_upload(
                db, context, owner_id, body.evidence_upload_id, UploadPurpose.EVIDENCE, now
            )
        raise ApiError(422, "unsupported_evidence", UNSUPPORTED_EVIDENCE) from None
    return run_detail_out(db, run, verifier)


@router.get(
    "/{run_id}/attachment",
    operation_id="downloadRunAttachment",
    response_model=schemas.DownloadOut,
)
def download_run_attachment(
    run_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.DownloadOut:
    """A short-lived URL to download the screenshot or log recorded with one of the
    caller's manual runs."""
    run = get_run(db, principal.user.id, run_id)
    stored = None if run is None else get_attachment(db, run.id)
    if run is None or stored is None:
        raise not_found("Attachment")
    return attachment_ticket(context.store, run.id, stored)

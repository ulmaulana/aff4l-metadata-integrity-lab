"""Run sets (F7, F8), their coverage matrix, export (F10) and share links.

A run set uses exactly one source container per signature form, so each
profile's matrix is measured on one source and gated by that source's
baseline run (M12).
"""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response

from coverage_api import run_set_reads, schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError, not_found
from coverage_api.processing import page_batch
from coverage_api.routes.common import IMPORT_BODY_LIMIT, JSON_BODY_LIMIT, adapters_for
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.views import batch_out, run_set_out, runs_out, share_link_out
from coverage_core.profile import ALL_PROFILES, Profile
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.accounts import lock_user
from coverage_db.audit import record_event
from coverage_db.containers import get_container
from coverage_db.enums import AuditAction, MutationId
from coverage_db.models import Container, RunSet
from coverage_db.operations import RunSetRequest, create_run_set
from coverage_db.queue import BatchScope, queue_for
from coverage_db.runs import ImportFailed, import_manifests, import_plan
from coverage_db.sharing import (
    create_share_link,
    delete_run_set,
    get_demo_run_set,
    get_run_set,
    list_run_sets,
    list_share_links,
    revoke_share_link,
)
from coverage_db.storage import unit_of_work

router = APIRouter(prefix="/api/run-sets", tags=["run sets"], responses=COMMON_RESPONSES)


def _owned(db: DbSession, principal: CurrentPrincipal, run_set_id: int) -> RunSet:
    run_set = get_run_set(db, principal.user.id, run_set_id)
    if run_set is None:
        raise not_found("Run set")
    return run_set


@router.get("", operation_id="listRunSets", response_model=schemas.RunSetPage)
def list_run_sets_route(
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.RunSetPage:
    page = list_run_sets(db, principal.user.id, limit=limit, offset=offset)
    return schemas.RunSetPage(
        items=[run_set_out(db, item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "",
    operation_id="createRunSet",
    response_model=schemas.RunSetOut,
    status_code=201,
    max_body_size=JSON_BODY_LIMIT,
)
def create_run_set_route(
    body: schemas.RunSetCreate, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.RunSetOut:
    """Mutate each source under each profile with the chosen mutations; one run per verifier.

    Defaults: every profile whose signature form has a source, and M1 to M12.
    """
    owner_id = principal.user.id
    forms = [source.signature_form for source in body.sources]
    if len(set(forms)) != len(forms):
        raise ApiError(
            422,
            "duplicate_source",
            "Creating the run set failed: give one source container per signature form.",
        )
    sources: dict[SignatureForm, Container] = {}
    for item in body.sources:
        container = get_container(db, owner_id, item.container_id)
        if container is None:
            raise not_found("Source container")
        sources[item.signature_form] = container
    profiles = (
        [Profile(p.hash_algorithm, p.signature_form) for p in body.profiles]
        if body.profiles
        else [profile for profile in ALL_PROFILES if profile.signature_form in sources]
    )
    request = RunSetRequest(
        name=body.name,
        sources=sources,
        profiles=list(dict.fromkeys(profiles)),
        mutations=list(dict.fromkeys(body.mutations or list(MutationId))),
        adapters=adapters_for(context, body.verifiers),
    )
    now = context.now()
    lock_user(db, owner_id)
    with unit_of_work(db, context.store) as files:
        created = create_run_set(
            db,
            files,
            context.deferrer,
            owner_id=owner_id,
            request=request,
            now=now,
            quota=context.quotas,
        )
        record_event(
            db,
            AuditAction.RUN_SET,
            actor_id=owner_id,
            now=now,
            target_type="run_set",
            target_id=created.run_set.id,
            details={"runs": len(created.runs), "skipped": len(created.skipped)},
        )
        record_event(
            db,
            AuditAction.RUN,
            actor_id=owner_id,
            now=now,
            target_type="run_set",
            target_id=created.run_set.id,
            details={"runs": len(created.runs)},
        )
    return run_set_out(db, created.run_set)


@router.get("/{run_set_id}", operation_id="getRunSet", response_model=schemas.RunSetOut)
def get_run_set_route(
    run_set_id: int, principal: CurrentPrincipal, db: DbSession
) -> schemas.RunSetOut:
    return run_set_out(db, _owned(db, principal, run_set_id))


@router.delete(
    "/{run_set_id}", operation_id="deleteRunSet", status_code=204, response_class=Response
)
def delete_run_set_route(
    run_set_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> Response:
    """Delete a run set, its runs and share links; its containers and mutations stay."""
    now = context.now()
    with unit_of_work(db, context.store) as files:
        if not delete_run_set(db, files, principal.user.id, run_set_id):
            raise not_found("Run set")
        record_event(
            db,
            AuditAction.RUN_SET_DELETE,
            actor_id=principal.user.id,
            now=now,
            target_type="run_set",
            target_id=run_set_id,
        )
    return Response(status_code=204)


@router.get(
    "/{run_set_id}/matrix", operation_id="getRunSetMatrix", response_model=schemas.MatrixOut
)
def get_run_set_matrix(
    run_set_id: int,
    principal: CurrentPrincipal,
    db: DbSession,
    hash_algorithm: HashAlgorithm | None = None,
    signature_form: SignatureForm | None = None,
) -> schemas.MatrixOut:
    """Mutations by verifiers for one profile, with detected / supported per verifier."""
    return run_set_reads.matrix(
        db, _owned(db, principal, run_set_id), hash_algorithm, signature_form
    )


def _audit_export(
    db: DbSession, principal: CurrentPrincipal, context: Context, run_set: RunSet, kind: str
) -> None:
    record_event(
        db,
        AuditAction.EXPORT,
        actor_id=principal.user.id,
        now=context.now(),
        target_type="run_set",
        target_id=run_set.id,
        details={"format": kind},
    )
    db.commit()


@router.get(
    "/{run_set_id}/export.csv",
    operation_id="exportRunSetCsv",
    response_class=Response,
    responses=run_set_reads.CSV_RESPONSE,
)
def export_run_set_csv(
    run_set_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> Response:
    run_set = _owned(db, principal, run_set_id)
    response = run_set_reads.export_csv(db, run_set)
    _audit_export(db, principal, context, run_set, "csv")
    return response


@router.get(
    "/{run_set_id}/export.json",
    operation_id="exportRunSetJson",
    response_class=Response,
    responses=run_set_reads.JSON_EXPORT_RESPONSE,
)
def export_run_set_json(
    run_set_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> Response:
    run_set = _owned(db, principal, run_set_id)
    response = run_set_reads.export_json(db, run_set)
    _audit_export(db, principal, context, run_set, "json")
    return response


@router.get(
    "/{run_set_id}/share-links",
    operation_id="listShareLinks",
    response_model=schemas.ShareLinksOut,
)
def list_share_links_route(
    run_set_id: int, principal: CurrentPrincipal, db: DbSession
) -> schemas.ShareLinksOut:
    run_set = _owned(db, principal, run_set_id)
    return schemas.ShareLinksOut(
        links=[share_link_out(link) for link in list_share_links(db, principal.user.id, run_set.id)]
    )


@router.post(
    "/{run_set_id}/share-links",
    operation_id="createShareLink",
    response_model=schemas.ShareLinkCreated,
    status_code=201,
    max_body_size=JSON_BODY_LIMIT,
)
def create_share_link_route(
    run_set_id: int,
    body: schemas.ShareLinkCreate,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.ShareLinkCreated:
    """A read-only link. The token is shown once; only its hash is stored."""
    run_set = _owned(db, principal, run_set_id)
    now = context.now()
    link, token = create_share_link(
        db, owner_id=principal.user.id, run_set=run_set, allow_rerun=body.allow_rerun, now=now
    )
    record_event(
        db,
        AuditAction.SHARE_CREATE,
        actor_id=principal.user.id,
        now=now,
        target_type="share_link",
        target_id=link.id,
        details={"run_set": run_set.id, "allow_rerun": body.allow_rerun},
    )
    db.commit()
    return schemas.ShareLinkCreated(**share_link_out(link).model_dump(), token=token)


@router.delete(
    "/{run_set_id}/share-links/{link_id}",
    operation_id="revokeShareLink",
    response_model=schemas.ShareLinkOut,
)
def revoke_share_link_route(
    run_set_id: int, link_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.ShareLinkOut:
    now = context.now()
    link = revoke_share_link(
        db, owner_id=principal.user.id, run_set_id=run_set_id, link_id=link_id, now=now
    )
    if link is None:
        raise not_found("Share link")
    record_event(
        db,
        AuditAction.SHARE_REVOKE,
        actor_id=principal.user.id,
        now=now,
        target_type="share_link",
        target_id=link.id,
    )
    db.commit()
    return share_link_out(link)


@router.post(
    "/{run_set_id}/process",
    operation_id="processRunSet",
    response_model=schemas.RunSetProcessOut,
    responses={202: {"model": schemas.RunSetProcessOut, "description": "A batch already runs"}},
)
def process_run_set(
    run_set_id: int,
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.RunSetProcessOut:
    """Process this run set's queued runs now, in one short batch (ADR 0006).

    The run set page calls this while it is open, so results appear without
    waiting for the minute schedule. Only this run set's queue is processed,
    and only one such batch runs per run set at a time: while one runs, the
    answer is 202 with `busy` true and nothing is started.
    """
    run_set = _owned(db, principal, run_set_id)
    db.rollback()  # release the read transaction while the batch runs
    busy, report = page_batch(
        context, BatchScope.RUN_SET, run_set.id, queue_for(run_set.id, run_set.owner_id)
    )
    if busy:
        response.status_code = 202
        return schemas.RunSetProcessOut(
            busy=True, batch=batch_out(report), run_set=run_set_out(db, run_set)
        )
    record_event(
        db,
        AuditAction.PROCESS,
        actor_id=principal.user.id,
        now=context.now(),
        target_type="run_set",
        target_id=run_set.id,
        details={"executed": report.executed},
    )
    db.commit()
    return schemas.RunSetProcessOut(
        busy=False,
        batch=batch_out(report),
        run_set=run_set_out(db, _owned(db, principal, run_set_id)),
    )


def _importable(db: DbSession, principal: CurrentPrincipal, run_set_id: int) -> RunSet:
    """A run set the caller may import into: their own, or the demo run set for an admin."""
    run_set = get_run_set(db, principal.user.id, run_set_id)
    if run_set is None and principal.is_admin:
        run_set = get_demo_run_set(db, run_set_id)
    if run_set is None:
        raise not_found("Run set")
    return run_set


@router.get(
    "/{run_set_id}/import-plan",
    operation_id="getImportPlan",
    response_model=schemas.ImportPlanOut,
)
def get_import_plan(
    run_set_id: int, principal: CurrentPrincipal, db: DbSession
) -> schemas.ImportPlanOut:
    """Every run waiting for a manifest made outside the service, with what the CLI
    needs to replay its mutation and check the mutated container's digest."""
    run_set = _importable(db, principal, run_set_id)
    return schemas.ImportPlanOut(
        run_set_id=run_set.id,
        items=[
            schemas.ImportPlanItemOut(
                run_id=item.run_id,
                verifier=item.verifier,
                verifier_version=item.verifier_version,
                profile=schemas.ProfileOut(
                    hash_algorithm=item.profile.hash_algorithm,
                    signature_form=item.profile.signature_form,
                ),
                recipe=item.recipe,
                source_digest=item.source_digest,
                mutated_digest=item.mutated_digest,
            )
            for item in import_plan(db, run_set.id)
        ],
    )


@router.post(
    "/{run_set_id}/imports",
    operation_id="importManifests",
    response_model=schemas.ImportOut,
    max_body_size=IMPORT_BODY_LIMIT,
)
def import_manifests_route(
    run_set_id: int,
    body: schemas.ImportIn,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.ImportOut:
    """Attach manifests the CLI made outside the service (aff4-forensic) to waiting runs.

    Each manifest must match a run of this run set by mutation, verifier and
    profile, and coverage_core must accept it (same recipe, source and mutated
    container digests, a known verifier version); its result is computed again
    here. If any manifest is refused, nothing is stored and every reason is
    listed.
    """
    run_set = _importable(db, principal, run_set_id)
    now = context.now()
    try:
        imported = import_manifests(db, run_set.id, body.manifests, context.adapters(), now)
    except ImportFailed as failure:
        db.rollback()
        raise ApiError(
            422,
            "import_rejected",
            f"Importing the manifests failed: {len(failure.problems)} of {len(body.manifests)} "
            "were refused, so none was stored.",
            {
                "problems": [
                    {"index": problem.index, "reason": problem.reason}
                    for problem in failure.problems
                ]
            },
        ) from None
    record_event(
        db,
        AuditAction.IMPORT,
        actor_id=principal.user.id,
        now=now,
        target_type="run_set",
        target_id=run_set.id,
        details={"runs": [run.id for run in imported]},
    )
    db.commit()
    return schemas.ImportOut(run_set_id=run_set.id, imported=runs_out(db, imported))

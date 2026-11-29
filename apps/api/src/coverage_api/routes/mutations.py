"""Mutation lab (F5) and metadata diff (F9).

Creating a mutation with N verifiers creates N runs; automated runs enter the
queue, manual runs wait for their recorded result.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError, not_found
from coverage_api.routes.common import CONTAINER_LIMIT, JSON_BODY_LIMIT, adapters_for
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.views import (
    diff_line_out,
    hash_impact_out,
    member_change_out,
    mutation_out,
    runs_out,
)
from coverage_core.diff import compare_members, hash_impact, member_diff
from coverage_core.inspector import inspect
from coverage_core.mutations import MutationRequest
from coverage_core.profile import Profile
from coverage_core.zipio import read_container
from coverage_db.accounts import lock_user
from coverage_db.audit import record_event
from coverage_db.containers import (
    get_container,
    get_mutation,
    list_mutations,
    mutation_containers,
)
from coverage_db.enums import AuditAction
from coverage_db.models import Mutation
from coverage_db.operations import mutate_and_store, start_runs
from coverage_db.sharing import get_run_set
from coverage_db.storage import unit_of_work

router = APIRouter(prefix="/api/mutations", tags=["mutations"], responses=COMMON_RESPONSES)


def _owned(db: DbSession, principal: CurrentPrincipal, mutation_id: int) -> Mutation:
    mutation = get_mutation(db, principal.user.id, mutation_id)
    if mutation is None:
        raise not_found("Mutation")
    return mutation


def _check_run_set_source(plan: dict[str, object], body: schemas.MutationCreate) -> None:
    sources = plan.get("sources")
    planned = {
        str(item["signature_form"]): int(item["container_id"])
        for item in (sources if isinstance(sources, list) else [])
        if isinstance(item, dict)
    }
    expected = planned.get(body.signature_form.value)
    if expected is not None and expected != body.source_container_id:
        raise ApiError(
            422,
            "run_set_source_mismatch",
            f"Adding to the run set failed: its {body.signature_form.label} source is "
            f"container {expected}; mutate that container instead.",
        )


@router.post(
    "",
    operation_id="createMutation",
    response_model=schemas.MutationCreated,
    status_code=201,
    max_body_size=JSON_BODY_LIMIT,
)
def create_mutation(
    body: schemas.MutationCreate, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.MutationCreated:
    owner_id = principal.user.id
    source = get_container(db, owner_id, body.source_container_id)
    if source is None:
        raise not_found("Source container")
    run_set_id: int | None = None
    if body.run_set_id is not None:
        run_set = get_run_set(db, owner_id, body.run_set_id)
        if run_set is None:
            raise not_found("Run set")
        _check_run_set_source(run_set.plan, body)
        run_set_id = run_set.id
    adapters = adapters_for(context, body.verifiers)
    request = MutationRequest(
        mutation=body.mutation,
        profile=Profile(body.hash_algorithm, body.signature_form),
        member=body.member,
        field_index=body.field_index,
        new_value=body.new_value,
        algorithm=body.algorithm,
        offset=body.offset,
        xor_mask=body.xor_mask,
    )
    now = context.now()
    lock_user(db, owner_id)
    with unit_of_work(db, context.store) as files:
        mutation = mutate_and_store(
            db,
            files,
            owner_id=owner_id,
            source=source,
            request=request,
            now=now,
            quota=context.quotas,
        )
        runs = (
            start_runs(
                db,
                context.deferrer,
                owner_id=owner_id,
                requested_by_id=owner_id,
                mutation=mutation,
                adapters=adapters,
                now=now,
                quota=context.quotas,
                run_set_id=run_set_id,
            )
            if adapters
            else []
        )
        record_event(
            db,
            AuditAction.MUTATION,
            actor_id=owner_id,
            now=now,
            target_type="mutation",
            target_id=mutation.id,
            details={"mutation": mutation.catalog_id.value, "runs": len(runs)},
        )
        if runs:
            record_event(
                db,
                AuditAction.RUN,
                actor_id=owner_id,
                now=now,
                target_type="mutation",
                target_id=mutation.id,
                details={"runs": [run.id for run in runs]},
            )
    return schemas.MutationCreated(mutation=mutation_out(mutation), runs=runs_out(db, runs))


@router.get("", operation_id="listMutations", response_model=schemas.MutationPage)
def list_mutations_route(
    principal: CurrentPrincipal,
    db: DbSession,
    source_container_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.MutationPage:
    page = list_mutations(
        db,
        principal.user.id,
        source_container_id=source_container_id,
        limit=limit,
        offset=offset,
    )
    return schemas.MutationPage(
        items=[mutation_out(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{mutation_id}", operation_id="getMutation", response_model=schemas.MutationOut)
def get_mutation_route(
    mutation_id: int, principal: CurrentPrincipal, db: DbSession
) -> schemas.MutationOut:
    return mutation_out(_owned(db, principal, mutation_id))


@router.get(
    "/{mutation_id}/members",
    operation_id="compareMutationMembers",
    response_model=schemas.MemberComparisonOut,
)
def compare_mutation_members(
    mutation_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.MemberComparisonOut:
    """Byte-level comparison of every member of the source and the mutated container."""
    mutation = _owned(db, principal, mutation_id)
    source, mutated = mutation_containers(db, mutation)
    source_data = context.store.get(source.storage_path, max_bytes=CONTAINER_LIMIT)
    mutated_data = context.store.get(mutated.storage_path, max_bytes=CONTAINER_LIMIT)
    source_parsed, mutated_parsed = read_container(source_data), read_container(mutated_data)
    source_info = inspect(source_data, source_parsed)
    mutated_info = inspect(mutated_data, mutated_parsed)
    changes = compare_members(source_parsed, mutated_parsed)
    return schemas.MemberComparisonOut(
        mutation_id=mutation.id,
        members=[member_change_out(change, source_info, mutated_info) for change in changes],
    )


@router.get("/{mutation_id}/diff", operation_id="getMutationDiff", response_model=schemas.DiffOut)
def get_mutation_diff(
    mutation_id: int,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
    member: Annotated[str, Query(min_length=1, max_length=512)],
) -> schemas.DiffOut:
    """Line diff of one metadata member between source and mutated container (F9)."""
    mutation = _owned(db, principal, mutation_id)
    source, mutated = mutation_containers(db, mutation)
    source_container = read_container(
        context.store.get(source.storage_path, max_bytes=CONTAINER_LIMIT)
    )
    mutated_container = read_container(
        context.store.get(mutated.storage_path, max_bytes=CONTAINER_LIMIT)
    )
    if member not in source_container and member not in mutated_container:
        raise not_found("Member")
    lines = member_diff(source_container, mutated_container, member)
    return schemas.DiffOut(
        mutation_id=mutation.id, member=member, lines=[diff_line_out(line) for line in lines]
    )


@router.get(
    "/{mutation_id}/hash-impact",
    operation_id="getMutationHashImpact",
    response_model=schemas.HashImpactsOut,
)
def get_mutation_hash_impact(
    mutation_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.HashImpactsOut:
    """Recorded against recomputed digests, with differing bits, in both containers (F9)."""
    mutation = _owned(db, principal, mutation_id)
    source, mutated = mutation_containers(db, mutation)
    return schemas.HashImpactsOut(
        mutation_id=mutation.id,
        source=[
            hash_impact_out(item)
            for item in hash_impact(
                read_container(context.store.get(source.storage_path, max_bytes=CONTAINER_LIMIT))
            )
        ],
        mutated=[
            hash_impact_out(item)
            for item in hash_impact(
                read_container(context.store.get(mutated.storage_path, max_bytes=CONTAINER_LIMIT))
            )
        ],
    )

"""Read access to one run set, shared by the owner, share-link and demo routes.

Callers resolve and authorize the run set first (owner query, live share
token, or the system account's demonstration run set); everything here is
scoped to that run set's id inside the query.
"""

from typing import Annotated, Any

from fastapi import Query
from fastapi.responses import Response
from sqlmodel import Session

from coverage_api import schemas
from coverage_api.errors import not_found
from coverage_api.routes.common import attachment, profile_of
from coverage_api.routes.common import container_download as signed_container_download
from coverage_api.views import matrix_out, run_detail_out, run_row_out
from coverage_core.export import to_csv, to_json
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.containers import get_container_in
from coverage_db.enums import MutationId, Result, RunStatus, Verdict
from coverage_db.models import RunSet
from coverage_db.runs import (
    RunFilters,
    all_run_set_runs,
    export_manifests,
    get_run_in_run_set,
    list_run_set_runs,
    run_set_matrix,
    run_set_verifiers,
    run_statuses,
)
from coverage_db.sharing import run_set_container_ids
from coverage_db.storage import ObjectStore

CSV_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {}}, "description": "One row per finished run"}
}
JSON_EXPORT_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"application/json": {}}, "description": "The run set with all manifests"}
}


def run_filters(
    result: Result | None = None,
    verifier: Annotated[str | None, Query(max_length=64)] = None,
    mutation: MutationId | None = None,
    mutation_id: int | None = None,
    status: RunStatus | None = None,
    baseline_verdict: Verdict | None = None,
) -> RunFilters:
    """Run list filters from the query string (result, verifier, mutation, status,
    baseline verdict)."""
    return RunFilters(
        result=result,
        verifier=verifier,
        catalog_id=mutation,
        mutation_id=mutation_id,
        status=status,
        baseline_verdict=baseline_verdict,
    )


def matrix(
    db: Session,
    run_set: RunSet,
    hash_algorithm: HashAlgorithm | None,
    signature_form: SignatureForm | None,
) -> schemas.MatrixOut:
    profile = profile_of(run_set, hash_algorithm, signature_form)
    built = run_set_matrix(db, run_set, profile)
    statuses = run_statuses(db, [int(cell.run_id) for cell in built.cells.values() if cell.run_id])
    return matrix_out(run_set, built, run_set_verifiers(db, run_set.id), statuses)


def runs_page(
    db: Session, run_set: RunSet, filters: RunFilters, limit: int, offset: int
) -> schemas.RunPage:
    page = list_run_set_runs(db, run_set.id, filters, limit=limit, offset=offset)
    return schemas.RunPage(
        items=[run_row_out(row) for row in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def run_detail(db: Session, run_set: RunSet, run_id: int) -> schemas.RunDetailOut:
    row = get_run_in_run_set(db, run_set.id, run_id)
    if row is None:
        raise not_found("Run")
    return run_detail_out(db, row.run, row.verifier)


def _export_document(db: Session, run_set: RunSet) -> list[Any]:
    return export_manifests(all_run_set_runs(db, run_set.id))


def export_csv(db: Session, run_set: RunSet) -> Response:
    return attachment(
        to_csv(_export_document(db, run_set)).encode("utf-8"),
        f"run-set-{run_set.id}.csv",
        "text/csv; charset=utf-8",
    )


def export_json(db: Session, run_set: RunSet) -> Response:
    summary = {
        "id": run_set.id,
        "name": run_set.name,
        "is_demo": run_set.is_demo,
        "created_at": run_set.created_at.isoformat(),
        "plan": run_set.plan,
    }
    return attachment(
        to_json(summary, _export_document(db, run_set)).encode("utf-8"),
        f"run-set-{run_set.id}.json",
        "application/json",
    )


def container_download(
    db: Session, store: ObjectStore, run_set: RunSet, container_id: int
) -> schemas.DownloadOut:
    """A signed URL for a source or mutated container used by one of the run set's runs."""
    container = get_container_in(db, container_id, run_set_container_ids(db, run_set.id))
    if container is None:
        raise not_found("Container")
    return signed_container_download(store, container)

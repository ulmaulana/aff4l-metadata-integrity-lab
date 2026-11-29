"""Workflows that store what coverage_core produces.

Shared by the API (for users) and the worker (for seeding the demonstration
run set). Domain work is done by coverage_core: building, reading under the
upload limits, preparing and applying mutations, recording manual results.
These functions only persist inputs and outputs.

They never commit. Callers wrap them in `storage.unit_of_work`, which commits,
or rolls back and removes the files written. Pass `quota=None` only for the
system account; user requests always pass the limits, and the caller locks the
account row first (`accounts.lock_user`).
"""

import datetime as dt
import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session

from coverage_core.adapters.base import ManualAdapter, VerifierAdapter
from coverage_core.builder import BuildOptions, build_container
from coverage_core.digests import container_digest
from coverage_core.errors import MutationNotApplicable
from coverage_core.limits import DEFAULT_LIMITS
from coverage_core.mutations import (
    MutationId,
    MutationRequest,
    MutationResult,
    Recipe,
    apply,
    prepare,
)
from coverage_core.pki import detect_form
from coverage_core.profile import Profile
from coverage_core.results import Verdict
from coverage_core.runs import RunManifest, record_manual_run
from coverage_core.spec import NAMED_SIGNATURE, SIGNATURE_FILE, SignatureForm
from coverage_core.zipio import Container as CoreContainer
from coverage_core.zipio import read_container
from coverage_db.containers import (
    UPLOAD_RETENTION,
    add_attachment,
    add_container,
    add_mutation,
    find_mutated_container,
    mutation_containers,
)
from coverage_db.enums import ContainerOrigin, RunStatus, UploadPurpose
from coverage_db.models import Container, Mutation, PendingUpload, Run, RunSet
from coverage_db.queue import RunDeferrer
from coverage_db.quotas import DEFAULT_QUOTAS, QuotaLimits, check_runs, check_storage
from coverage_db.runs import (
    create_run,
    ensure_verifier,
    promote_pending_runs,
    run_profile,
    runs_in_service,
    store_manifest,
)
from coverage_db.sharing import add_run_set
from coverage_db.storage import FileKind, Files
from coverage_db.uploads import complete_pending_upload

CONTAINER_LIMIT = DEFAULT_LIMITS.max_container_bytes


class OperationError(Exception):
    """A request cannot be carried out as asked; the message is safe to show."""


class RunStateError(OperationError):
    """The run is not in the state the operation needs."""


def signature_form_of(container: CoreContainer) -> SignatureForm | None:
    """The form of the container's signature, from its PEM label; None when unsigned."""
    names = [SIGNATURE_FILE] if SIGNATURE_FILE in container else []
    names += [name for name in container.names if NAMED_SIGNATURE.match(name) and name not in names]
    for name in names:
        data = container.data(name)
        if data is not None:
            return detect_form(data)
    return None


def store_upload(
    session: Session,
    files: Files,
    *,
    owner_id: int,
    data: bytes,
    display_name: str,
    now: dt.datetime,
    quota: QuotaLimits | None,
    stored_key: str | None = None,
    upload_id: int | None = None,
) -> Container:
    """Validate an uploaded container in memory and record it for 14 days.

    `stored_key` names the object the data was read from (the copy of a
    completed upload, whose `upload_id` reservation the data replaces);
    without it the data is written to the store (seeding, tests).
    """
    parsed = read_container(data)
    if quota is not None:
        check_storage(session, owner_id, len(data), quota, exclude_upload_id=upload_id)
    return add_container(
        session,
        files,
        owner_id=owner_id,
        data=data,
        digest=container_digest(data),
        origin=ContainerOrigin.UPLOADED,
        display_name=display_name,
        signature_form=signature_form_of(parsed),
        expires_at=now + UPLOAD_RETENTION,
        now=now,
        stored_key=stored_key,
    )


def complete_upload(
    session: Session,
    files: Files,
    *,
    upload: PendingUpload,
    now: dt.datetime,
    quota: QuotaLimits | None,
) -> Container:
    """Record a completed container upload (F3).

    The uploaded object is first copied inside the store to a fresh key, which
    no signed URL can write; the copy is read into memory, validated and
    recorded, and the object under the upload key is deleted after the commit.
    Raises ObjectMissing when nothing was uploaded, and ContainerRejected,
    QuotaExceeded or ObjectTooLarge when the copy is refused (the transaction
    then fails and the copy is removed; the caller then calls `reject_upload`).
    """
    if upload.purpose is not UploadPurpose.CONTAINER:
        raise OperationError("This upload is not a container upload.")
    key = files.copy(upload.object_key, upload.owner_id, FileKind.CONTAINER)
    data = files.store.get(key, max_bytes=min(upload.max_bytes, CONTAINER_LIMIT))
    container = store_upload(
        session,
        files,
        owner_id=upload.owner_id,
        data=data,
        display_name=upload.display_name or "uploaded container",
        now=now,
        quota=quota,
        stored_key=key,
        upload_id=upload.id,
    )
    complete_pending_upload(session, upload, now)
    files.remove_after_commit([upload.object_key])
    return container


def reject_upload(session: Session, files: Files, upload: PendingUpload, now: dt.datetime) -> None:
    """Mark a refused upload used and delete its object after the commit.

    The row stays until the signed URL expires (see coverage_db.uploads).
    """
    complete_pending_upload(session, upload, now)
    files.remove_after_commit([upload.object_key])


def build_and_store(
    session: Session,
    files: Files,
    *,
    owner_id: int,
    options: BuildOptions,
    display_name: str,
    now: dt.datetime,
    quota: QuotaLimits | None,
) -> Container:
    """Build a reference container (F2) and store it without expiry."""
    result = build_container(options)
    if quota is not None:
        check_storage(session, owner_id, len(result.data), quota)
    return add_container(
        session,
        files,
        owner_id=owner_id,
        data=result.data,
        digest=result.digest,
        origin=ContainerOrigin.BUILT,
        display_name=display_name,
        build_summary=result.summary(),
        signature_form=result.signature_form,
        now=now,
    )


def _store_mutation(
    session: Session,
    files: Files,
    *,
    owner_id: int,
    source: Container,
    profile: Profile,
    result: MutationResult,
    now: dt.datetime,
    quota: QuotaLimits | None,
) -> Mutation:
    catalog_id = result.recipe.mutation
    # Every mutation, the M12 baseline included, is stored as written by core's
    # deterministic writer, so the baseline run sees the same archive layout.
    if quota is not None and (
        find_mutated_container(session, owner_id, result.digest, source.expires_at) is None
    ):
        check_storage(session, owner_id, len(result.data), quota)
    mutated = add_container(
        session,
        files,
        owner_id=owner_id,
        data=result.data,
        digest=result.digest,
        origin=ContainerOrigin.MUTATED,
        display_name=f"{source.display_name} ({catalog_id.value})",
        signature_form=signature_form_of(result.container),
        expires_at=source.expires_at,
        now=now,
    )
    return add_mutation(
        session,
        owner_id=owner_id,
        source=source,
        mutated=mutated,
        catalog_id=catalog_id,
        hash_algorithm=profile.hash_algorithm,
        signature_form=profile.signature_form,
        recipe=result.recipe.to_dict(),
        recipe_digest=result.recipe.digest,
        changed_members=list(result.changed_members),
        now=now,
    )


def mutate_and_store(
    session: Session,
    files: Files,
    *,
    owner_id: int,
    source: Container,
    request: MutationRequest,
    now: dt.datetime,
    quota: QuotaLimits | None,
) -> Mutation:
    """Prepare and apply one mutation of an owned container, then store it (F5)."""
    if source.owner_id != owner_id:
        raise PermissionError("the source container belongs to another account")
    source_bytes = files.store.get(source.storage_path, max_bytes=CONTAINER_LIMIT)
    recipe = prepare(request, source_bytes, now=now)
    result = apply(recipe, source_bytes)
    return _store_mutation(
        session,
        files,
        owner_id=owner_id,
        source=source,
        profile=request.profile,
        result=result,
        now=now,
        quota=quota,
    )


def start_runs(
    session: Session,
    defer: RunDeferrer,
    *,
    owner_id: int,
    requested_by_id: int,
    mutation: Mutation,
    adapters: Sequence[VerifierAdapter],
    now: dt.datetime,
    quota: QuotaLimits | None,
    run_set_id: int | None = None,
) -> list[Run]:
    """One run per verifier for a mutation (F7); automated runs enter the queue."""
    if not adapters:
        raise OperationError("Choose at least one verifier.")
    if quota is not None:
        check_runs(session, requested_by_id, len(adapters), now, quota)
    runs = [
        create_run(
            session,
            owner_id=owner_id,
            requested_by_id=requested_by_id,
            mutation=mutation,
            verifier=ensure_verifier(session, adapter, now),
            now=now,
            run_set_id=run_set_id,
        )
        for adapter in adapters
    ]
    promote_pending_runs(
        session, defer, requested_by_id, now, limit=(quota or DEFAULT_QUOTAS).queued_jobs
    )
    return runs


def rerun(
    session: Session,
    defer: RunDeferrer,
    *,
    run: Run,
    requested_by_id: int,
    adapter: VerifierAdapter,
    now: dt.datetime,
    quota: QuotaLimits | None,
    share_link_id: int | None = None,
) -> Run:
    """A new run of the same mutation and verifier, in the same run set (F7).

    `share_link_id` marks an examiner's re-run started through a share link.
    """
    mutation = session.get(Mutation, run.mutation_id)
    if mutation is None or mutation.owner_id != run.owner_id:
        raise OperationError("The mutation of this run no longer exists.")
    if quota is not None:
        check_runs(session, requested_by_id, 1, now, quota)
    new_run = create_run(
        session,
        owner_id=run.owner_id,
        requested_by_id=requested_by_id,
        mutation=mutation,
        verifier=ensure_verifier(session, adapter, now),
        now=now,
        run_set_id=run.run_set_id,
        rerun_of_id=run.id,
        share_link_id=share_link_id,
    )
    promote_pending_runs(
        session, defer, requested_by_id, now, limit=(quota or DEFAULT_QUOTAS).queued_jobs
    )
    return new_run


@dataclass(frozen=True, slots=True)
class RunSetRequest:
    name: str
    sources: Mapping[SignatureForm, Container]
    profiles: Sequence[Profile]
    mutations: Sequence[MutationId]
    adapters: Sequence[VerifierAdapter]


@dataclass(frozen=True, slots=True)
class SkippedMutation:
    profile: Profile
    mutation: MutationId
    reason: str


@dataclass(frozen=True, slots=True)
class CreatedRunSet:
    run_set: RunSet
    runs: list[Run] = field(default_factory=list)
    mutations: list[Mutation] = field(default_factory=list)
    skipped: list[SkippedMutation] = field(default_factory=list)


def _plan(request: RunSetRequest, skipped: Sequence[SkippedMutation]) -> dict[str, Any]:
    return {
        "sources": [
            {"signature_form": form.value, "container_id": container.id, "digest": container.digest}
            for form, container in request.sources.items()
        ],
        "profiles": [profile.to_dict() for profile in request.profiles],
        "mutations": [mutation.value for mutation in request.mutations],
        "verifiers": [
            {
                "key": adapter.key,
                "version": adapter.version,
                "mode": adapter.mode.value,
                "in_service": runs_in_service(adapter.key, adapter.mode),
            }
            for adapter in request.adapters
        ],
        "skipped": [
            {
                "profile": item.profile.to_dict(),
                "mutation": item.mutation.value,
                "reason": item.reason,
            }
            for item in skipped
        ],
    }


def _validate_run_set(owner_id: int, request: RunSetRequest) -> None:
    if not request.name.strip():
        raise OperationError("Name the run set.")
    if not request.profiles or not request.mutations or not request.adapters:
        raise OperationError("A run set needs at least one profile, mutation and verifier.")
    for form, source in request.sources.items():
        if source.owner_id != owner_id:
            raise PermissionError("a run set source belongs to another account")
        if source.signature_form is not form:
            found = source.signature_form.label if source.signature_form else "not signed"
            raise OperationError(
                f"The {form.label} source must be signed in that form; it is {found}."
            )
    for profile in request.profiles:
        if profile.signature_form not in request.sources:
            raise OperationError(
                f"Add a {profile.signature_form.label} source for the {profile.key} profile."
            )


def create_run_set(
    session: Session,
    files: Files,
    defer: RunDeferrer,
    *,
    owner_id: int,
    request: RunSetRequest,
    now: dt.datetime,
    quota: QuotaLimits | None,
    is_demo: bool = False,
) -> CreatedRunSet:
    """Mutate each source under each profile and start one run per verifier (F7, F8).

    Mutations that do not apply to a source are skipped and listed in the plan.
    """
    _validate_run_set(owner_id, request)
    source_bytes = {
        form: files.store.get(container.storage_path, max_bytes=CONTAINER_LIMIT)
        for form, container in request.sources.items()
    }
    prepared: list[tuple[Profile, Container, MutationResult]] = []
    skipped: list[SkippedMutation] = []
    for profile in request.profiles:
        source = request.sources[profile.signature_form]
        data = source_bytes[profile.signature_form]
        for mutation_id in dict.fromkeys(request.mutations):
            try:
                recipe = prepare(MutationRequest(mutation_id, profile), data, now=now)
            except MutationNotApplicable as error:
                skipped.append(SkippedMutation(profile, mutation_id, str(error)))
                continue
            prepared.append((profile, source, apply(recipe, data)))
    if not prepared:
        raise OperationError("None of the chosen mutations applies to the sources.")

    if quota is not None:
        new_files: dict[str, int] = {}
        for _, source, result in prepared:
            if result.digest in new_files:
                continue
            if find_mutated_container(session, owner_id, result.digest, source.expires_at) is None:
                new_files[result.digest] = len(result.data)
        check_storage(session, owner_id, sum(new_files.values()), quota)
        check_runs(session, owner_id, len(prepared) * len(request.adapters), now, quota)

    run_set = add_run_set(
        session,
        owner_id=owner_id,
        name=request.name.strip(),
        plan=_plan(request, skipped),
        now=now,
        is_demo=is_demo,
    )
    verifiers = [ensure_verifier(session, adapter, now) for adapter in request.adapters]
    created = CreatedRunSet(run_set=run_set, skipped=skipped)
    for profile, source, result in prepared:
        mutation = _store_mutation(
            session,
            files,
            owner_id=owner_id,
            source=source,
            profile=profile,
            result=result,
            now=now,
            quota=None,  # checked in aggregate above
        )
        created.mutations.append(mutation)
        for verifier in verifiers:
            created.runs.append(
                create_run(
                    session,
                    owner_id=owner_id,
                    requested_by_id=owner_id,
                    mutation=mutation,
                    verifier=verifier,
                    now=now,
                    run_set_id=run_set.id,
                )
            )
    promote_pending_runs(session, defer, owner_id, now, limit=(quota or DEFAULT_QUOTAS).queued_jobs)
    return created


@dataclass(frozen=True, slots=True)
class ManualEvidence:
    """A screenshot or log the recorder uploaded, already checked by type and size."""

    data: bytes
    content_type: str
    upload: PendingUpload | None = None
    """The pending upload the data came from."""
    stored_key: str | None = None
    """The fresh copy of the upload that holds the data (see `copy_evidence`)."""


def copy_evidence(files: Files, upload: PendingUpload) -> str:
    """Copy an uploaded screenshot or log to a fresh key no signed URL can write."""
    return files.copy(upload.object_key, upload.owner_id, FileKind.ATTACHMENT)


def record_manual_result(
    session: Session,
    files: Files,
    *,
    run: Run,
    recorder_id: int,
    adapter: ManualAdapter,
    verdict: Verdict,
    tool_version: str,
    note: str,
    evidence: ManualEvidence | None,
    now: dt.datetime,
    quota: QuotaLimits | None,
) -> RunManifest:
    """Record the verdict an examiner observed in a manual verifier (F6)."""
    if run.status is not RunStatus.AWAITING_MANUAL:
        raise RunStateError("This run is not waiting for a manual result.")
    mutation = session.get(Mutation, run.mutation_id)
    if mutation is None or mutation.owner_id != run.owner_id:
        raise OperationError("The mutation of this run no longer exists.")
    _, mutated = mutation_containers(session, mutation)
    evidence_sha256 = hashlib.sha256(evidence.data).hexdigest() if evidence else None
    if evidence is not None and quota is not None:
        check_storage(
            session,
            recorder_id,
            len(evidence.data),
            quota,
            exclude_upload_id=evidence.upload.id if evidence.upload else None,
        )
    manifest = record_manual_run(
        adapter,
        Recipe.from_dict(mutation.recipe),
        mutated.digest,
        run_profile(run),
        verdict=verdict,
        tool_version=tool_version,
        note=note,
        evidence_sha256=evidence_sha256,
        started_at=run.created_at,
    )
    store_manifest(session, run, manifest, now)
    if evidence is not None and evidence_sha256 is not None:
        add_attachment(
            session,
            files,
            owner_id=recorder_id,
            run_id=run.id,
            data=evidence.data,
            sha256=evidence_sha256,
            content_type=evidence.content_type,
            now=now,
            stored_key=evidence.stored_key,
        )
        if evidence.upload is not None:
            complete_pending_upload(session, evidence.upload, now)
            files.remove_after_commit([evidence.upload.object_key])
    return manifest

import datetime as dt
import json
from collections.abc import Callable, Mapping
from typing import Any

import pytest
from sqlalchemy import text
from sqlmodel import Session, col, select

from coverage_core.adapters import ReferenceAdapter
from coverage_core.adapters.base import ManualAdapter, VerifierAdapter
from coverage_core.builder import BuildOptions, SignatureOptions, sample_files
from coverage_core.digests import container_digest
from coverage_core.errors import ContainerRejected, MutationNotApplicable
from coverage_core.limits import DEFAULT_LIMITS
from coverage_core.mutations import MutationId, MutationRequest, Recipe
from coverage_core.pki import KeyType
from coverage_core.profile import ALL_PROFILES, Profile
from coverage_core.results import Result, Verdict
from coverage_core.runs import execute_run
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db import containers, operations, quotas, runs, uploads
from coverage_db.enums import ContainerOrigin, RunStatus, UploadPurpose
from coverage_db.models import Container, Mutation, Run, User
from coverage_db.queue import EXECUTE_RUN, RUNS_QUEUE, RunDeferrer, queue_for
from coverage_db.quotas import QuotaExceeded, QuotaKind, QuotaLimits
from coverage_db.storage import LocalObjectStore, ObjectMissing, unit_of_work

pytestmark = pytest.mark.postgres

NOW = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)
CMS_SHA256 = Profile(HashAlgorithm.SHA256, SignatureForm.CMS)
LIMITS = QuotaLimits()
LIMIT = DEFAULT_LIMITS.max_container_bytes


def upload(db: Session, store: LocalObjectStore, owner: User, data: bytes) -> Container:
    with unit_of_work(db, store) as files:
        return operations.store_upload(
            db,
            files,
            owner_id=owner.id,
            data=data,
            display_name="fixture.aff4l",
            now=NOW,
            quota=LIMITS,
        )


def mutate(
    db: Session, store: LocalObjectStore, owner: User, source: Container, request: MutationRequest
) -> Mutation:
    with unit_of_work(db, store) as files:
        return operations.mutate_and_store(
            db, files, owner_id=owner.id, source=source, request=request, now=NOW, quota=LIMITS
        )


def start(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    owner: User,
    mutation: Mutation,
    adapters: list[VerifierAdapter],
    quota: QuotaLimits = LIMITS,
) -> list[Run]:
    with unit_of_work(db, store):
        return operations.start_runs(
            db,
            deferrer,
            owner_id=owner.id,
            requested_by_id=owner.id,
            mutation=mutation,
            adapters=adapters,
            now=NOW,
            quota=quota,
        )


def jobs(db: Session) -> list[tuple[str, str, dict[str, Any]]]:
    rows = (
        db.connection()
        .execute(text("SELECT task_name, queue_name, args FROM procrastinate_jobs ORDER BY id"))
        .all()
    )
    return [(row.task_name, row.queue_name, row.args) for row in rows]


def test_upload_is_validated_in_memory_and_expires_after_14_days(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    owner = make_user("1")
    stored = upload(db, store, owner, cms_bytes)
    assert stored.origin is ContainerOrigin.UPLOADED
    assert stored.digest == container_digest(cms_bytes)
    assert stored.signature_form is SignatureForm.CMS
    assert stored.expires_at == NOW + dt.timedelta(days=14)
    assert store.get(stored.storage_path, max_bytes=LIMIT) == cms_bytes
    with pytest.raises(ContainerRejected):
        upload(db, store, owner, b"not a zip file")
    assert len(list(store.list_objects())) == 1


def test_completing_a_signed_upload_records_the_object_or_rejects_it(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    owner = make_user("2")
    pending = uploads.create_pending_upload(
        db,
        owner_id=owner.id,
        purpose=UploadPurpose.CONTAINER,
        max_bytes=LIMIT,
        content_type="application/zip",
        display_name="browser.aff4l",
        now=NOW,
    )
    db.commit()
    with pytest.raises(ObjectMissing), unit_of_work(db, store) as files:
        operations.complete_upload(db, files, upload=pending, now=NOW, quota=LIMITS)
    store.put(pending.object_key, cms_bytes, "application/zip")
    with unit_of_work(db, store) as files:
        container = operations.complete_upload(db, files, upload=pending, now=NOW, quota=LIMITS)
    assert container.storage_path == pending.object_key
    assert container.display_name == "browser.aff4l"
    assert (
        uploads.get_pending_upload(db, owner.id, pending.id, UploadPurpose.CONTAINER, NOW) is None
    )

    bad = uploads.create_pending_upload(
        db,
        owner_id=owner.id,
        purpose=UploadPurpose.CONTAINER,
        max_bytes=LIMIT,
        content_type="application/zip",
        now=NOW,
    )
    db.commit()
    store.put(bad.object_key, b"not a container", "application/zip")
    with pytest.raises(ContainerRejected), unit_of_work(db, store) as files:
        operations.complete_upload(db, files, upload=bad, now=NOW, quota=LIMITS)
    with unit_of_work(db, store) as files:
        operations.reject_upload(db, files, bad)
    assert not store.exists(bad.object_key)
    assert store.exists(pending.object_key)


def test_pending_uploads_belong_to_their_owner_and_expire(
    db: Session, make_user: Callable[[str], User]
) -> None:
    alice, bob = make_user("3"), make_user("4")
    pending = uploads.create_pending_upload(
        db,
        owner_id=alice.id,
        purpose=UploadPurpose.EVIDENCE,
        max_bytes=10,
        content_type="image/png",
        now=NOW,
    )
    db.commit()
    assert pending.object_key.startswith(f"{alice.id}/")
    assert uploads.get_pending_upload(db, bob.id, pending.id, UploadPurpose.EVIDENCE, NOW) is None
    assert (
        uploads.get_pending_upload(db, alice.id, pending.id, UploadPurpose.CONTAINER, NOW) is None
    )
    later = NOW + uploads.UPLOAD_URL_LIFETIME
    assert (
        uploads.get_pending_upload(db, alice.id, pending.id, UploadPurpose.EVIDENCE, later) is None
    )


def test_build_stores_a_reference_container_without_expiry(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User]
) -> None:
    owner = make_user("5")
    options = BuildOptions(
        files=sample_files(),
        signature=SignatureOptions(SignatureForm.RAW, key_type=KeyType.ECDSA_P256),
        seed="db-build-test",
    )
    with unit_of_work(db, store) as files:
        built = operations.build_and_store(
            db,
            files,
            owner_id=owner.id,
            options=options,
            display_name="built",
            now=NOW,
            quota=LIMITS,
        )
    assert built.origin is ContainerOrigin.BUILT
    assert built.expires_at is None
    assert built.signature_form is SignatureForm.RAW


def test_mutation_changes_exactly_the_listed_members_and_is_stored_once(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    owner = make_user("6")
    source = upload(db, store, owner, cms_bytes)
    first = mutate(db, store, owner, source, MutationRequest(MutationId.M1, CMS_SHA256))
    assert first.changed_members == ["information.turtle"]
    second = mutate(db, store, owner, source, MutationRequest(MutationId.M1, CMS_SHA256))
    assert second.mutated_container_id == first.mutated_container_id
    baseline = mutate(db, store, owner, source, MutationRequest(MutationId.M12, CMS_SHA256))
    rewritten = containers.get_container(db, owner.id, baseline.mutated_container_id)
    assert rewritten is not None
    assert rewritten.origin is ContainerOrigin.MUTATED
    assert rewritten.digest == source.digest  # the writer reproduces builder containers


def test_mutation_that_does_not_apply_is_refused_and_stores_nothing(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], unsigned_bytes: bytes
) -> None:
    owner = make_user("7")
    source = upload(db, store, owner, unsigned_bytes)
    with pytest.raises(MutationNotApplicable):
        mutate(db, store, owner, source, MutationRequest(MutationId.M7, CMS_SHA256))
    assert containers.list_mutations(db, owner.id).total == 0
    assert len(list(store.list_objects())) == 1


def test_rows_of_one_owner_are_invisible_to_another(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    alice, bob = make_user("10"), make_user("11")
    source = upload(db, store, alice, cms_bytes)
    mutation = mutate(db, store, alice, source, MutationRequest(MutationId.M5, CMS_SHA256))
    assert containers.get_container(db, bob.id, source.id) is None
    assert containers.get_mutation(db, bob.id, mutation.id) is None
    assert containers.list_containers(db, bob.id).total == 0
    with pytest.raises(PermissionError):
        mutate(db, store, bob, source, MutationRequest(MutationId.M1, CMS_SHA256))
    with unit_of_work(db, store) as files:
        assert not containers.delete_container(db, files, bob.id, source.id)


def test_runs_get_their_state_from_where_the_verifier_runs(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    adapters: Mapping[str, VerifierAdapter],
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("20")
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M1, CMS_SHA256))
    created = start(db, store, deferrer, owner, mutation, list(adapters.values()))
    by_verifier: dict[str, Run] = {}
    for run in created:
        db.refresh(run)
        verifier = runs.get_verifier(db, run.verifier_id)
        assert verifier is not None
        by_verifier[verifier.key] = run
    assert by_verifier["reference"].status is RunStatus.QUEUED
    assert by_verifier["aff4-forensic"].status is RunStatus.AWAITING_IMPORT
    assert by_verifier["factum-rs"].status is RunStatus.AWAITING_MANUAL
    assert by_verifier["gemino"].manual
    assert jobs(db) == [(EXECUTE_RUN, RUNS_QUEUE, {"run_id": by_verifier["reference"].id})]


def test_a_failed_transaction_leaves_neither_run_nor_job(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("21")
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M1, CMS_SHA256))
    with pytest.raises(RuntimeError), unit_of_work(db, store):
        operations.start_runs(
            db,
            deferrer,
            owner_id=owner.id,
            requested_by_id=owner.id,
            mutation=mutation,
            adapters=[ReferenceAdapter()],
            now=NOW,
            quota=LIMITS,
        )
        raise RuntimeError("a later step failed")
    assert db.exec(select(Run)).all() == []
    assert jobs(db) == []


def run_set_with(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    owner: User,
    sources: dict[SignatureForm, Container],
    profiles: tuple[Profile, ...],
    mutations: tuple[MutationId, ...],
    adapters: list[VerifierAdapter],
) -> operations.CreatedRunSet:
    with unit_of_work(db, store) as files:
        return operations.create_run_set(
            db,
            files,
            deferrer,
            owner_id=owner.id,
            request=operations.RunSetRequest(
                name="Fixture run set",
                sources=sources,
                profiles=profiles,
                mutations=mutations,
                adapters=adapters,
            ),
            now=NOW,
            quota=LIMITS,
        )


def test_run_set_covers_profiles_mutations_and_verifiers_in_its_own_queue(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
    raw_bytes: bytes,
) -> None:
    owner = make_user("30")
    cms = upload(db, store, owner, cms_bytes)
    raw = upload(db, store, owner, raw_bytes)
    created = run_set_with(
        db,
        store,
        deferrer,
        owner,
        {SignatureForm.CMS: cms, SignatureForm.RAW: raw},
        ALL_PROFILES,
        tuple(MutationId),
        [ReferenceAdapter()],
    )
    assert len(created.runs) == 48
    assert created.run_set.plan["verifiers"][0]["in_service"] is True
    counts = runs.status_counts(db, col(Run.run_set_id) == created.run_set.id)
    assert counts == {RunStatus.QUEUED: 20, RunStatus.PENDING: 28}
    assert {queue for _, queue, _ in jobs(db)} == {queue_for(created.run_set.id)}


def test_claims_stop_at_five_executing_runs(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("40")
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M12, CMS_SHA256))
    created = start(db, store, deferrer, owner, mutation, [ReferenceAdapter()] * 7)
    outcomes = []
    for run in created:
        outcomes.append(runs.claim_run(db, run.id, NOW).status)
        db.commit()
    assert outcomes == [runs.ClaimStatus.CLAIMED] * 5 + [runs.ClaimStatus.BUSY] * 2
    assert runs.claim_run(db, created[0].id, NOW).status is runs.ClaimStatus.NOT_QUEUED
    db.commit()
    assert runs.defer_again(db, deferrer, created[5].id)
    db.commit()
    assert runs.executing_count(db) == 5


def test_claim_execute_finish_and_refill_the_queue(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("41")
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M12, CMS_SHA256))
    first, second = start(
        db, store, deferrer, owner, mutation, [ReferenceAdapter()] * 2, QuotaLimits(queued_jobs=1)
    )
    assert (first.status, second.status) == (RunStatus.QUEUED, RunStatus.PENDING)
    outcome = runs.claim_run(db, first.id, NOW)
    db.commit()
    assert outcome.run is not None
    assert outcome.run.attempt == 1
    mutated = store.get(outcome.run.mutated_container_key, max_bytes=LIMIT)
    manifest = execute_run(ReferenceAdapter(), outcome.run.recipe, mutated, outcome.run.profile)
    assert runs.finish_run(db, deferrer, first.id, manifest, NOW)
    db.commit()
    db.refresh(first)
    db.refresh(second)
    assert first.status is RunStatus.FINISHED
    assert first.baseline_verdict is Verdict.VALID
    assert second.status is RunStatus.QUEUED  # the freed slot was refilled
    assert not runs.finish_run(db, deferrer, first.id, manifest, NOW)


def test_a_cut_off_run_is_retried_once_then_recorded_as_error(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    adapters: Mapping[str, VerifierAdapter],
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("42")
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M1, CMS_SHA256))
    (run,) = start(db, store, deferrer, owner, mutation, [ReferenceAdapter()])
    stalled = dt.timedelta(minutes=5)
    assert runs.claim_run(db, run.id, NOW).status is runs.ClaimStatus.CLAIMED
    db.commit()
    later = NOW + dt.timedelta(minutes=10)
    first = runs.recover_stalled_runs(db, deferrer, adapters, later, stalled_after=stalled)
    db.commit()
    assert first.requeued == [run.id]
    db.refresh(run)
    assert run.status is RunStatus.QUEUED
    assert runs.claim_run(db, run.id, later).run is not None
    db.commit()
    second = runs.recover_stalled_runs(
        db, deferrer, adapters, later + dt.timedelta(minutes=10), stalled_after=stalled
    )
    db.commit()
    assert second.failed == [run.id]
    final = db.get(Run, run.id, populate_existing=True)
    assert final is not None
    assert final.status is RunStatus.FINISHED
    assert final.result is Result.ERROR
    assert final.manifest is not None
    assert "cut off 2 times" in str(final.manifest["error"])


def relabelled_reference_manifest(
    store: LocalObjectStore, mutation: Mutation, mutated: Container, profile: Profile
) -> dict[str, Any]:
    """Fixture: the reference verifier's real report on the mutated container,
    relabelled as the aff4-forensic adapter to exercise the import path (the
    same stand-in packages/core uses). It is not aff4-forensic output."""
    data = store.get(mutated.storage_path, max_bytes=LIMIT)
    manifest = execute_run(ReferenceAdapter(), Recipe.from_dict(mutation.recipe), data, profile)
    exported = json.loads(json.dumps(manifest.to_dict()))
    exported.update(
        verifier="aff4-forensic", verifier_name="aff4-forensic", verifier_version="0.1.2"
    )
    return dict(exported)


def test_import_plan_and_import_attach_manifests_made_outside_the_service(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    adapters: Mapping[str, VerifierAdapter],
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("50")
    source = upload(db, store, owner, cms_bytes)
    created = run_set_with(
        db,
        store,
        deferrer,
        owner,
        {SignatureForm.CMS: source},
        (CMS_SHA256,),
        (MutationId.M1, MutationId.M12),
        [adapters["aff4-forensic"]],
    )
    plan = runs.import_plan(db, created.run_set.id)
    assert [item.recipe["mutation"] for item in plan] == ["M1", "M12"]
    assert all(item.source_digest == source.digest for item in plan)
    manifests = []
    for mutation in created.mutations:
        mutated = containers.get_container(db, owner.id, mutation.mutated_container_id)
        assert mutated is not None
        manifests.append(relabelled_reference_manifest(store, mutation, mutated, CMS_SHA256))
    tampered = dict(manifests[0], container_digest="0" * 64)
    with pytest.raises(runs.ImportFailed) as failed:
        runs.import_manifests(db, created.run_set.id, [tampered, manifests[1]], adapters, NOW)
    db.rollback()
    assert [(p.index, p.reason) for p in failed.value.problems] == [
        (0, "the mutated container differs")
    ]
    assert runs.import_plan(db, created.run_set.id) != []
    imported = runs.import_manifests(db, created.run_set.id, manifests, adapters, NOW)
    db.commit()
    assert {run.status for run in imported} == {RunStatus.FINISHED}
    assert all(run.imported for run in imported)
    assert runs.import_plan(db, created.run_set.id) == []
    with pytest.raises(runs.ImportFailed):
        runs.import_manifests(db, created.run_set.id, manifests[:1], adapters, NOW)
    matrix = runs.run_set_matrix(db, created.run_set, CMS_SHA256)
    assert all(cell.imported for cell in matrix.cells.values())


def test_rerun_creates_a_new_run_in_the_same_run_set(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner, examiner = make_user("60"), make_user("61")
    source = upload(db, store, owner, cms_bytes)
    created = run_set_with(
        db,
        store,
        deferrer,
        owner,
        {SignatureForm.CMS: source},
        (CMS_SHA256,),
        (MutationId.M5,),
        [ReferenceAdapter()],
    )
    original = created.runs[0]
    with unit_of_work(db, store):
        again = operations.rerun(
            db,
            deferrer,
            run=original,
            requested_by_id=examiner.id,
            adapter=ReferenceAdapter(),
            now=NOW,
            quota=LIMITS,
        )
    assert (again.owner_id, again.requested_by_id) == (owner.id, examiner.id)
    assert again.run_set_id == created.run_set.id
    assert quotas.usage(db, examiner.id, NOW).runs_today == 1


def test_manual_run_records_an_uploaded_screenshot(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    adapters: Mapping[str, VerifierAdapter],
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("70")
    gemino = adapters["gemino"]
    assert isinstance(gemino, ManualAdapter)
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M7, CMS_SHA256))
    (run,) = start(db, store, deferrer, owner, mutation, [gemino])
    assert run.status is RunStatus.AWAITING_MANUAL
    pending = uploads.create_pending_upload(
        db,
        owner_id=owner.id,
        purpose=UploadPurpose.EVIDENCE,
        max_bytes=5 * 1024 * 1024,
        content_type="text/plain",
        run_id=run.id,
        now=NOW,
    )
    db.commit()
    store.put(pending.object_key, b"fixture log line\n", "text/plain")
    evidence = operations.ManualEvidence(b"fixture log line\n", "text/plain", pending)
    with unit_of_work(db, store) as files:
        manifest = operations.record_manual_result(
            db,
            files,
            run=run,
            recorder_id=owner.id,
            adapter=gemino,
            verdict=Verdict.VALID,
            tool_version="2.11.0 (fixture note)",
            note="Reported as valid.",
            evidence=evidence,
            now=NOW,
            quota=LIMITS,
        )
    assert manifest.manual
    assert manifest.result is not Result.DETECTED
    attachment = containers.get_attachment(db, run.id)
    assert attachment is not None
    assert attachment.storage_path == pending.object_key
    assert uploads.pending_keys(db) == set()


def test_storage_and_run_quotas(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("80")
    tight = QuotaLimits(storage_bytes=len(cms_bytes) + 10)
    with unit_of_work(db, store) as files:
        operations.store_upload(
            db, files, owner_id=owner.id, data=cms_bytes, display_name="a", now=NOW, quota=tight
        )
    with pytest.raises(QuotaExceeded) as caught, unit_of_work(db, store) as files:
        operations.store_upload(
            db, files, owner_id=owner.id, data=cms_bytes, display_name="b", now=NOW, quota=tight
        )
    assert caught.value.kind is QuotaKind.STORAGE
    source = containers.list_containers(db, owner.id).items[0]
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M1, CMS_SHA256))
    with pytest.raises(QuotaExceeded) as runs_caught:
        start(
            db,
            store,
            deferrer,
            owner,
            mutation,
            [ReferenceAdapter()] * 3,
            QuotaLimits(runs_per_day=2),
        )
    assert runs_caught.value.kind is QuotaKind.RUNS_PER_DAY


def test_deleting_a_source_removes_what_was_made_from_it(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("90")
    source = upload(db, store, owner, cms_bytes)
    mutation = mutate(db, store, owner, source, MutationRequest(MutationId.M2, CMS_SHA256))
    start(db, store, deferrer, owner, mutation, [ReferenceAdapter()])
    assert len(list(store.list_objects())) == 2
    with unit_of_work(db, store) as files:
        assert containers.delete_container(db, files, owner.id, source.id)
    assert db.exec(select(Run)).all() == []
    assert list(store.list_objects()) == []

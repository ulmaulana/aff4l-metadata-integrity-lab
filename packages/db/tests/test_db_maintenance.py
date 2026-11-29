import datetime as dt
import os
from collections.abc import Callable

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from coverage_core.adapters import ReferenceAdapter
from coverage_core.mutations import MutationId
from coverage_core.profile import Profile
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db import (
    accounts,
    admin,
    maintenance,
    operations,
    quotas,
    rate_limit,
    sharing,
    uploads,
)
from coverage_db.audit import list_events, record_event
from coverage_db.containers import add_container
from coverage_db.enums import AuditAction, ContainerOrigin, RunStatus, UploadPurpose
from coverage_db.models import AuditEvent, Container, RateLimitWindow, Run, User
from coverage_db.queue import RunDeferrer
from coverage_db.quotas import QuotaLimits
from coverage_db.storage import FileKind, LocalObjectStore, StorageError, new_key, unit_of_work

pytestmark = pytest.mark.postgres

NOW = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)
CMS_SHA256 = Profile(HashAlgorithm.SHA256, SignatureForm.CMS)
LIMITS = QuotaLimits()


def run_set_for(
    db: Session, store: LocalObjectStore, deferrer: RunDeferrer, owner: User, data: bytes
) -> operations.CreatedRunSet:
    with unit_of_work(db, store) as files:
        source = operations.store_upload(
            db, files, owner_id=owner.id, data=data, display_name="src", now=NOW, quota=LIMITS
        )
        return operations.create_run_set(
            db,
            files,
            deferrer,
            owner_id=owner.id,
            request=operations.RunSetRequest(
                name="Fixture run set",
                sources={SignatureForm.CMS: source},
                profiles=[CMS_SHA256],
                mutations=[MutationId.M1, MutationId.M12],
                adapters=[ReferenceAdapter()],
            ),
            now=NOW,
            quota=LIMITS,
        )


def test_expired_uploads_are_removed_with_their_mutations_runs_and_objects(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("1")
    run_set_for(db, store, deferrer, owner, cms_bytes)
    assert len(list(store.list_objects())) == 3
    assert maintenance.purge_expired_uploads(db, store, NOW + dt.timedelta(days=13)) == 0
    assert maintenance.purge_expired_uploads(db, store, NOW + dt.timedelta(days=14)) == 3
    assert db.exec(select(Container)).all() == []
    assert db.exec(select(Run)).all() == []
    assert list(store.list_objects()) == []
    assert list_events(db, action=AuditAction.PURGE).total == 1


def test_built_containers_never_expire(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    owner = make_user("2")
    with unit_of_work(db, store) as files:
        add_container(
            db,
            files,
            owner_id=owner.id,
            data=cms_bytes,
            digest="0" * 64,
            origin=ContainerOrigin.BUILT,
            display_name="built",
            now=NOW,
        )
    assert maintenance.purge_expired_uploads(db, store, NOW + dt.timedelta(days=400)) == 0


def test_account_deletion_removes_rows_and_objects_and_anonymizes_events(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    alice, bob = make_user("10"), make_user("11")
    created = run_set_for(db, store, deferrer, alice, cms_bytes)
    run_set_for(db, store, deferrer, bob, cms_bytes)
    with unit_of_work(db, store):
        sharing.create_share_link(
            db, owner_id=alice.id, run_set=created.run_set, allow_rerun=True, now=NOW
        )
        operations.rerun(
            db,
            deferrer,
            run=created.runs[0],
            requested_by_id=bob.id,
            adapter=ReferenceAdapter(),
            now=NOW,
            quota=LIMITS,
        )
        pending = uploads.create_pending_upload(
            db,
            owner_id=alice.id,
            purpose=UploadPurpose.CONTAINER,
            max_bytes=100,
            content_type="application/zip",
            now=NOW,
        )
        record_event(db, AuditAction.SIGN_IN, actor_id=alice.id, now=NOW)
        accounts.mark_for_deletion(db, alice.id, NOW)
    store.put(pending.object_key, b"half uploaded", "application/zip")
    assert maintenance.purge_deleted_accounts(db, store, NOW, b"fixture key") == 1
    assert db.get(User, alice.id) is None
    remaining = db.exec(select(Container)).all()
    assert {container.owner_id for container in remaining} == {bob.id}
    assert {run.owner_id for run in db.exec(select(Run)).all()} == {bob.id}
    stored = {entry.key for entry in store.list_objects()}
    assert stored == {container.storage_path for container in remaining}
    actors = {event.actor_id for event in db.exec(select(AuditEvent)).all()}
    assert alice.id not in actors
    assert maintenance.purge_deleted_accounts(db, store, NOW, b"fixture key") == 0


def test_expired_sessions_and_rate_windows_are_removed(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("20")
    live = accounts.create_session(db, user.id, NOW)
    old = accounts.create_session(db, user.id, NOW - dt.timedelta(days=15))
    rate_limit.hit(db, "a" * 64, NOW - dt.timedelta(hours=2), 120)
    rate_limit.hit(db, "b" * 64, NOW, 120)
    # A registration counter of the last hour is kept until that window has ended.
    rate_limit.hit(db, "c" * 64, NOW - dt.timedelta(minutes=50), 5, dt.timedelta(hours=1))
    db.commit()
    assert maintenance.expire_sessions(db, NOW) == 2
    assert accounts.resolve_session(db, live.token, NOW) is not None
    assert accounts.resolve_session(db, old.token, NOW) is None
    kept = sorted(row.key_hash for row in db.exec(select(RateLimitWindow)).all())
    assert kept == ["b" * 64, "c" * 64]


def test_abandoned_uploads_expire_with_their_objects(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User]
) -> None:
    owner = make_user("21")
    pending = uploads.create_pending_upload(
        db,
        owner_id=owner.id,
        purpose=UploadPurpose.CONTAINER,
        max_bytes=100,
        content_type="application/zip",
        now=NOW,
    )
    db.commit()
    store.put(pending.object_key, b"never completed", "application/zip")
    assert maintenance.expire_pending_uploads(db, store, NOW) == 0
    later = NOW + uploads.UPLOAD_URL_LIFETIME
    assert maintenance.expire_pending_uploads(db, store, later) == 1
    assert not store.exists(pending.object_key)


def test_completed_uploads_keep_their_row_and_reservation_until_the_url_expires(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    owner = make_user("22")
    pending = uploads.create_pending_upload(
        db,
        owner_id=owner.id,
        purpose=UploadPurpose.CONTAINER,
        max_bytes=10**7,
        content_type="application/zip",
        now=NOW,
    )
    db.commit()
    store.put(pending.object_key, cms_bytes, "application/zip")
    with unit_of_work(db, store) as files:
        container = operations.complete_upload(db, files, upload=pending, now=NOW, quota=None)
    assert container.storage_path != pending.object_key  # recorded from a fresh copy
    assert not store.exists(pending.object_key)
    assert store.exists(container.storage_path)
    assert quotas.reserved_bytes(db, owner.id) == 10**7  # the URL could still store that much
    store.put(pending.object_key, b"sent again through the still valid URL", "application/zip")
    old = dt.datetime.now(dt.UTC).timestamp() - 7200
    os.utime(store.path(pending.object_key), (old, old))
    assert maintenance.sweep_orphan_objects(db, store, dt.datetime.now(dt.UTC)) == 0  # not orphan
    assert store.get(container.storage_path, max_bytes=10**7) == cms_bytes  # never replaced
    later = NOW + uploads.UPLOAD_URL_LIFETIME
    assert maintenance.expire_pending_uploads(db, store, later) == 1
    assert not store.exists(pending.object_key)
    assert store.exists(container.storage_path)
    assert quotas.reserved_bytes(db, owner.id) == 0


def test_maintenance_continues_past_storage_failures(
    db: Session,
    store: LocalObjectStore,
    make_user: Callable[[str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = make_user("23")
    pending = uploads.create_pending_upload(
        db,
        owner_id=owner.id,
        purpose=UploadPurpose.CONTAINER,
        max_bytes=100,
        content_type="application/zip",
        now=NOW - dt.timedelta(hours=3),
    )
    accounts.mark_for_deletion(db, make_user("24").id, NOW)
    db.commit()

    def unavailable(*args: object, **kwargs: object) -> None:
        raise StorageError("Supabase Storage answered 503")

    monkeypatch.setattr(store, "list_objects", unavailable)
    monkeypatch.setattr(store, "list_ledger", unavailable)
    monkeypatch.setattr(store, "delete", unavailable)
    report = maintenance.run_maintenance(db, store, NOW, b"fixture key")
    assert report.orphan_objects == 0  # the sweep could not list objects
    assert report.deleted_accounts == 1  # the ledger could not be read; marked ones still go
    assert report.expired_uploads == 1  # the row goes; its object is left for a later sweep
    assert db.get(type(pending), pending.id) is None


def test_orphan_objects_are_swept_after_the_grace_period(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User], cms_bytes: bytes
) -> None:
    owner = make_user("30")
    with unit_of_work(db, store) as files:
        kept = add_container(
            db,
            files,
            owner_id=owner.id,
            data=cms_bytes,
            digest="1" * 64,
            origin=ContainerOrigin.BUILT,
            display_name="kept",
            now=NOW,
        )
    stray = new_key(owner.id, FileKind.CONTAINER)
    fresh = new_key(owner.id, FileKind.ATTACHMENT)
    store.put(stray, b"stray", "application/zip")
    store.put(fresh, b"fresh", "text/plain")
    old = dt.datetime.now(dt.UTC).timestamp() - 7200
    os.utime(store.path(stray), (old, old))
    os.utime(store.path(kept.storage_path), (old, old))
    assert maintenance.sweep_orphan_objects(db, store, dt.datetime.now(dt.UTC)) == 1
    assert not store.exists(stray)
    assert store.exists(fresh)
    assert store.exists(kept.storage_path)


def test_rate_limit_counts_per_address_and_minute(db: Session) -> None:
    key = rate_limit.address_hash("203.0.113.7", b"fixture key")
    assert key != rate_limit.address_hash("203.0.113.7", b"another key")
    assert "203.0.113.7" not in key
    decisions = [rate_limit.hit(db, key, NOW, 3) for _ in range(4)]
    assert [d.allowed for d in decisions] == [True, True, True, False]
    assert decisions[-1].count == 4
    assert 1 <= decisions[-1].retry_after_seconds <= 61
    assert rate_limit.hit(db, key, NOW + dt.timedelta(minutes=1), 3).allowed
    assert rate_limit.hit(
        db, rate_limit.address_hash("198.51.100.1", b"fixture key"), NOW, 3
    ).allowed


def test_ipv6_clients_are_counted_by_their_64_prefix() -> None:
    assert rate_limit.bucket_for("2001:db8:1:2:aaaa::1") == "2001:db8:1:2::/64"
    assert rate_limit.bucket_for("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert rate_limit.bucket_for("2001:db8:1:3::1") == "2001:db8:1:3::/64"
    assert rate_limit.bucket_for("::ffff:203.0.113.7") == "203.0.113.7"
    assert rate_limit.bucket_for("203.0.113.7") == "203.0.113.7"
    assert rate_limit.bucket_for("unknown") == "unknown"


def test_share_links_resolve_until_revoked_or_the_owner_is_suspended(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner, other = make_user("40"), make_user("41")
    created = run_set_for(db, store, deferrer, owner, cms_bytes)
    with pytest.raises(PermissionError):
        sharing.create_share_link(
            db, owner_id=other.id, run_set=created.run_set, allow_rerun=False, now=NOW
        )
    link, token = sharing.create_share_link(
        db, owner_id=owner.id, run_set=created.run_set, allow_rerun=False, now=NOW
    )
    db.commit()
    assert sharing.resolve_share_token(db, token) is not None
    assert sharing.resolve_share_token(db, token + "x") is None
    accounts.set_suspended(db, owner.id, True, NOW)
    db.commit()
    assert sharing.resolve_share_token(db, token) is None
    accounts.set_suspended(db, owner.id, False, NOW)
    revoked = sharing.revoke_share_link(
        db, owner_id=owner.id, run_set_id=created.run_set.id, link_id=link.id, now=NOW
    )
    db.commit()
    assert revoked is not None
    assert sharing.resolve_share_token(db, token) is None
    assert len(sharing.run_set_container_ids(db, created.run_set.id)) == 3


def test_demo_run_set_must_belong_to_the_system_account(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("50")
    sharing.add_run_set(db, owner_id=user.id, name="not demo", plan={}, now=NOW, is_demo=True)
    db.commit()
    assert sharing.latest_demo_run_set(db) is None
    system = accounts.ensure_system_user(db, NOW)
    demo = sharing.add_run_set(db, owner_id=system.id, name="Demo", plan={}, now=NOW, is_demo=True)
    db.commit()
    found = sharing.latest_demo_run_set(db)
    assert found is not None
    assert found.id == demo.id


def test_queue_status_and_account_usage_for_the_admin(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    owner = make_user("60")
    created = run_set_for(db, store, deferrer, owner, cms_bytes)
    job_id = created.runs[0].job_id
    db.connection().execute(
        text("UPDATE procrastinate_jobs SET status = 'failed' WHERE id = :id"), {"id": job_id}
    )
    db.commit()
    status = admin.queue_status(db)
    counts = {(item.queue, item.status): item.count for item in status.jobs}
    queue = f"run-set-{created.run_set.id}"
    assert counts == {(queue, "failed"): 1, (queue, "todo"): 1}
    assert status.failures[0].run_id == created.runs[0].id
    assert status.run_statuses == {RunStatus.QUEUED: 2}
    page = admin.list_accounts(db, NOW)
    assert page.total == 1
    assert page.items[0].usage.runs_today == 2

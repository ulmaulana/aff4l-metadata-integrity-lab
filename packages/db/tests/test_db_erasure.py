"""The erasure ledger keeps deletions that a database restore would undo."""

import datetime as dt
import hashlib
import json
from collections.abc import Callable, Iterator

import pytest
from sqlmodel import Session, select

from coverage_db import accounts, erasure, maintenance
from coverage_db.models import User
from coverage_db.storage import LocalObjectStore, StorageError, StoredObject

pytestmark = pytest.mark.postgres

NOW = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)
KEY = erasure.ledger_hmac_key("fixture-internal-secret")


def account(db: Session, username: str, created: dt.datetime, user_id: int | None = None) -> User:
    """A fixture account; `user_id` recreates a row with a given id, as a restore does."""
    user = User(username=username, display_name="Fixture Person", created_at=created)
    if user_id is not None:
        user.id = user_id
    db.add(user)
    db.commit()
    return user


def test_ledger_entries_hold_only_the_request_time(store: LocalObjectStore) -> None:
    created = NOW - dt.timedelta(days=3)
    key = erasure.record_erasure(store, KEY, 4242, created, NOW)
    expected = erasure.account_hash(4242, created, KEY)
    assert key == f"erasure-ledger/{expected}.json"
    payload = json.loads(store.get(key, max_bytes=1000))
    assert payload == {"requested_at": NOW.isoformat()}
    raw = store.get(key, max_bytes=1000).decode()
    assert "4242" not in raw
    assert list(store.list_objects()) == []  # ledger entries are never orphans


def test_the_identity_is_the_account_id_and_its_creation_time() -> None:
    created = dt.datetime(2026, 11, 1, 8, 30, 0, 120, tzinfo=dt.UTC)
    assert erasure.account_identity(7, created) == "user:7:2026-11-01T08:30:00.000120+00:00"
    jakarta = created.astimezone(dt.timezone(dt.timedelta(hours=7)))
    assert erasure.account_hash(7, jakarta, KEY) == erasure.account_hash(7, created, KEY)
    assert erasure.account_hash(8, created, KEY) != erasure.account_hash(7, created, KEY)
    later = created + dt.timedelta(microseconds=1)
    assert erasure.account_hash(7, later, KEY) != erasure.account_hash(7, created, KEY)


def test_an_account_brought_back_by_a_restore_is_purged(
    db: Session, store: LocalObjectStore, make_user: Callable[[str], User]
) -> None:
    other = make_user("7")
    restored = account(db, "restored", NOW - dt.timedelta(days=30))
    erasure.record_erasure(store, KEY, restored.id, restored.created_at, NOW - dt.timedelta(days=2))
    # The restored row has no deletion mark: the dump predates the request.
    assert restored.deleted_at is None
    assert maintenance.purge_deleted_accounts(db, store, NOW, KEY) == 1
    remaining = {user.id for user in db.exec(select(User)).all()}
    assert restored.id not in remaining
    assert other.id in remaining


def test_a_later_account_with_the_same_username_and_id_is_kept(
    db: Session, store: LocalObjectStore
) -> None:
    gone = account(db, "reused", NOW - dt.timedelta(days=30))
    gone_id, gone_created = gone.id, gone.created_at
    erasure.record_erasure(store, KEY, gone_id, gone_created, NOW - dt.timedelta(days=1))
    db.delete(gone)
    db.commit()
    # The freed username, and even the freed id, are taken by a new account.
    again = account(db, "reused", NOW - dt.timedelta(hours=2), user_id=gone_id)
    assert maintenance.purge_deleted_accounts(db, store, NOW, KEY) == 0
    assert db.get(User, again.id) is not None


def test_ledger_entries_older_than_eight_days_are_removed(
    db: Session, store: LocalObjectStore
) -> None:
    erasure.record_erasure(store, KEY, 1, NOW, NOW - dt.timedelta(days=9))
    erasure.record_erasure(store, KEY, 2, NOW, NOW - dt.timedelta(days=7))
    maintenance.purge_deleted_accounts(db, store, NOW, KEY)
    hashes = {entry.entry_hash for entry in erasure.ledger_entries(store)}
    assert hashes == {erasure.account_hash(2, NOW, KEY)}


def test_unreadable_ledger_objects_are_ignored(store: LocalObjectStore) -> None:
    key = erasure.record_erasure(store, KEY, 1, NOW, NOW)
    store.delete([key])
    store.put(key, b"not json", "application/json")
    assert erasure.ledger_entries(store) == []


def test_ledger_names_are_keyed_hashes_of_the_internal_secret() -> None:
    plain = hashlib.sha256(erasure.account_identity(4242, NOW).encode()).hexdigest()
    keyed = erasure.account_hash(4242, NOW, KEY)
    assert keyed != plain  # a guessed account cannot be tested without the secret
    other = erasure.account_hash(4242, NOW, erasure.ledger_hmac_key("rotated"))
    assert other != keyed  # rotating the secret orphans entries written under the old one
    assert erasure.ledger_hmac_key(None) == erasure.LOCAL_LEDGER_KEY
    assert erasure.ledger_hmac_key("") == erasure.LOCAL_LEDGER_KEY


def test_entries_written_under_another_key_match_nobody(
    db: Session, store: LocalObjectStore
) -> None:
    restored = account(db, "restored", NOW - dt.timedelta(days=30))
    old_key = erasure.ledger_hmac_key("old")
    erasure.record_erasure(store, old_key, restored.id, restored.created_at, NOW)
    assert maintenance.purge_deleted_accounts(db, store, NOW, KEY) == 0
    assert db.get(User, restored.id) is not None


def test_purging_continues_when_the_ledger_cannot_be_read(
    db: Session,
    store: LocalObjectStore,
    make_user: Callable[[str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marked = make_user("8")
    accounts.mark_for_deletion(db, marked.id, NOW)
    db.commit()

    def broken() -> Iterator[StoredObject]:
        raise StorageError("listing objects: Supabase Storage answered 503")

    monkeypatch.setattr(store, "list_ledger", broken)
    assert maintenance.purge_deleted_accounts(db, store, NOW, KEY) == 1

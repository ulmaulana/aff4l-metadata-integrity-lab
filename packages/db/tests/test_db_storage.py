import datetime as dt
import os
from typing import cast

import pytest
from sqlmodel import Session

from coverage_db.storage import (
    FileKind,
    InvalidSignature,
    LocalObjectStore,
    ObjectMissing,
    ObjectTooLarge,
    StorageError,
    new_key,
    owner_of,
    unit_of_work,
)

MINUTE = dt.timedelta(minutes=1)


class RecordingSession:
    """Stands in for a database session: records commit and rollback."""

    def __init__(self, fail_on_commit: bool = False) -> None:
        self.fail_on_commit = fail_on_commit
        self.events: list[str] = []

    def commit(self) -> None:
        self.events.append("commit")
        if self.fail_on_commit:
            raise RuntimeError("commit failed")

    def rollback(self) -> None:
        self.events.append("rollback")


def test_keys_are_opaque_and_name_their_owner() -> None:
    key = new_key(7, FileKind.CONTAINER)
    assert key.startswith("7/")
    assert key.endswith(".aff4l")
    assert owner_of(key) == 7
    assert new_key(7, FileKind.CONTAINER) != key


def test_put_get_delete_and_size_limit(store: LocalObjectStore) -> None:
    key = new_key(7, FileKind.CONTAINER)
    store.put(key, b"container bytes", "application/zip")
    assert store.get(key, max_bytes=100) == b"container bytes"
    with pytest.raises(ObjectTooLarge):
        store.get(key, max_bytes=3)
    store.delete([key])
    store.delete([key])  # deleting twice is not an error
    with pytest.raises(ObjectMissing):
        store.get(key, max_bytes=100)


@pytest.mark.parametrize(
    "key",
    [
        "../etc/passwd",
        "7/../../x.aff4l",
        "7/information.turtle",
        "/7/" + "a" * 32 + ".aff4l",
        "7\\" + "a" * 32 + ".aff4l",
        "seven/" + "a" * 32 + ".aff4l",
        "7/" + "A" * 32 + ".aff4l",
        "7/" + "a" * 32 + ".exe",
    ],
)
def test_keys_that_are_not_generated_are_refused(store: LocalObjectStore, key: str) -> None:
    with pytest.raises(StorageError):
        store.path(key)
    with pytest.raises(StorageError):
        store.signed_download(key, filename="x", content_type="x", expires_in=MINUTE)


def test_list_objects_holds_only_generated_keys(store: LocalObjectStore) -> None:
    kept = new_key(3, FileKind.ATTACHMENT)
    store.put(kept, b"x", "text/plain")
    (store.root / "3" / "notes.txt").write_text("stray")
    (store.root / "misc").mkdir()
    assert [entry.key for entry in store.list_objects()] == [kept]


def test_signed_urls_are_relative_and_verify_only_for_their_operation(
    store: LocalObjectStore,
) -> None:
    key = new_key(5, FileKind.CONTAINER)
    upload = store.signed_upload(
        key, content_type="application/zip", max_bytes=1000, expires_in=MINUTE
    )
    assert upload.url.startswith("/api/storage/local/")
    assert upload.method == "PUT"
    token = upload.url.rsplit("/", 1)[1]
    now = dt.datetime.now(dt.UTC)
    grant = store.verify(token, "put", now)
    assert grant.key == key
    assert grant.max_bytes == 1000
    with pytest.raises(InvalidSignature):
        store.verify(token, "get", now)
    with pytest.raises(InvalidSignature):
        store.verify(token, "put", now + dt.timedelta(minutes=5))
    body, _, mac = token.partition(".")
    with pytest.raises(InvalidSignature):
        store.verify(body + "." + mac[:-2] + "AA", "put", now)
    other = LocalObjectStore(store.root)  # another process has another signing key
    with pytest.raises(InvalidSignature):
        other.verify(token, "put", now)
    download = store.signed_download(
        key, filename="container-1.aff4l", content_type="application/zip", expires_in=MINUTE
    )
    assert download.method == "GET"
    assert store.verify(download.url.rsplit("/", 1)[1], "get", now).filename == "container-1.aff4l"


def test_unit_of_work_removes_written_objects_on_failure(store: LocalObjectStore) -> None:
    session = RecordingSession()
    written: list[str] = []
    with pytest.raises(ValueError), unit_of_work(cast(Session, session), store) as files:
        written.append(files.write(1, b"a", FileKind.CONTAINER, "application/zip"))
        raise ValueError("step failed")
    assert session.events == ["rollback"]
    assert not store.exists(written[0])


def test_unit_of_work_removes_written_objects_when_commit_fails(store: LocalObjectStore) -> None:
    session = RecordingSession(fail_on_commit=True)
    written: list[str] = []
    with pytest.raises(RuntimeError), unit_of_work(cast(Session, session), store) as files:
        written.append(files.write(1, b"a", FileKind.CONTAINER, "application/zip"))
    assert session.events == ["commit", "rollback"]
    assert not store.exists(written[0])


def test_unit_of_work_removes_deleted_rows_objects_only_after_commit(
    store: LocalObjectStore,
) -> None:
    old = new_key(1, FileKind.CONTAINER)
    store.put(old, b"old", "application/zip")
    session = RecordingSession()
    with unit_of_work(cast(Session, session), store) as files:
        new = files.write(1, b"new", FileKind.CONTAINER, "application/zip")
        files.remove_after_commit([old])
        assert store.exists(old)
    assert session.events == ["commit"]
    assert not store.exists(old)
    assert store.exists(new)


def test_owner_directory_is_removed_only_when_empty(store: LocalObjectStore) -> None:
    key = new_key(9, FileKind.CONTAINER)
    store.put(key, b"x", "application/zip")
    store.remove_owner_directory(9)
    assert store.exists(key)
    old = dt.datetime.now(dt.UTC).timestamp() - 10
    os.utime(store.path(key), (old, old))
    assert next(iter(store.list_objects())).modified_at.timestamp() == pytest.approx(old, abs=1)
    store.delete([key])
    store.remove_owner_directory(9)
    assert not (store.root / "9").exists()

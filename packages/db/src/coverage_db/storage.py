"""Object storage for container files and manual-run evidence (docs/adr/0005-hosting.md).

`ObjectStore` is the interface; two backends implement it:

- `LocalObjectStore` (here): a directory, for development, tests and the
  Windows presentation. Its signed URLs are relative paths to the api's
  local-only `/api/storage/local/{token}` endpoint on the same origin, signed
  with a per-process key.
- `SupabaseObjectStore` (coverage_api.supabase_storage): a private Supabase
  Storage bucket through its REST API.

Object keys are opaque: `<owner id>/<random hex>.<kind>`. No part of a key
ever comes from user input or from a container member name. The browser only
ever gets a short-lived signed URL for one upload or one download. One prefix
is reserved for the erasure ledger (coverage_db.erasure):
`erasure-ledger/<sha256 hex>.json`; it never counts as an orphan.

`Files` ties object writes to a database transaction: objects written inside
a failed transaction are removed, and objects of deleted rows are removed only
after the deleting transaction commits.

An upload is never used under the key its signed URL can write: on completion
the object is copied inside the store to a fresh key (`Files.copy`), the copy
is validated and recorded, and the upload key is deleted, so a signed URL that
is still valid cannot replace the validated object.
"""

import base64
import contextlib
import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from sqlmodel import Session

LOCAL_STORAGE_PATH = "/api/storage/local/"


class FileKind(StrEnum):
    CONTAINER = "aff4l"
    ATTACHMENT = "bin"


_KEY = re.compile(r"^(?P<owner>[0-9]{1,12})/(?P<name>[0-9a-f]{32})\.(?P<kind>aff4l|bin)$")
LEDGER_PREFIX = "erasure-ledger"
_LEDGER_KEY = re.compile(rf"^{LEDGER_PREFIX}/(?P<name>[0-9a-f]{{64}})\.json$")


class StorageError(Exception):
    """A storage operation failed; the message names the step, never the content."""


class ObjectMissing(StorageError):
    """No object exists under the key."""


class ObjectTooLarge(StorageError):
    """The object is larger than the caller allows."""


class InvalidSignature(StorageError):
    """A local signed URL is malformed, forged or expired."""


def new_key(owner_id: int, kind: FileKind) -> str:
    """A fresh opaque object key for one owner."""
    return f"{int(owner_id)}/{uuid.uuid4().hex}.{kind.value}"


def check_key(key: str) -> str:
    if _KEY.fullmatch(key) is None and _LEDGER_KEY.fullmatch(key) is None:
        raise StorageError("object key has an unexpected form")
    return key


def ledger_key(entry_hash: str) -> str:
    """The key of one erasure-ledger entry (a SHA-256 hex digest)."""
    return check_key(f"{LEDGER_PREFIX}/{entry_hash}.json")


def ledger_hash(key: str) -> str | None:
    match = _LEDGER_KEY.fullmatch(key)
    return None if match is None else match["name"]


def owner_of(key: str) -> int:
    match = _KEY.fullmatch(key)
    if match is None:
        raise StorageError("object key has an unexpected form")
    return int(match["owner"])


@dataclass(frozen=True, slots=True)
class SignedRequest:
    """A URL the browser may use once, before it expires, for one object.

    Absolute for Supabase Storage; a relative /api/ path for the local backend.
    """

    url: str
    method: str
    headers: dict[str, str]
    expires_at: dt.datetime


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    modified_at: dt.datetime


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None:
        """Store bytes under a new key."""

    def get(self, key: str, max_bytes: int) -> bytes:
        """Read an object into memory; ObjectMissing or ObjectTooLarge otherwise."""

    def delete(self, keys: Sequence[str]) -> None:
        """Remove objects; missing ones are not an error."""

    def copy(self, source: str, target: str) -> None:
        """Copy an object to a new key inside the store; ObjectMissing if there is none."""

    def signed_upload(
        self, key: str, *, content_type: str, max_bytes: int, expires_in: dt.timedelta
    ) -> SignedRequest:
        """A URL the browser can upload one object to."""

    def signed_download(
        self, key: str, *, filename: str, content_type: str, expires_in: dt.timedelta
    ) -> SignedRequest:
        """A URL the browser can download one object from."""

    def list_objects(self) -> Iterator[StoredObject]:
        """Every container and attachment object (for the orphan sweep); no ledger entries."""

    def list_ledger(self) -> Iterator[StoredObject]:
        """Every erasure-ledger entry."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True, slots=True)
class LocalGrant:
    """What a verified local signed URL allows."""

    operation: str
    key: str
    max_bytes: int
    content_type: str
    filename: str | None


class LocalObjectStore:
    """Objects as files under one directory, with api-signed URLs."""

    def __init__(self, root: Path, signing_key: bytes | None = None) -> None:
        self.root = root.resolve()
        self._signing_key = signing_key or secrets.token_bytes(32)

    def ensure_root(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        match = _KEY.fullmatch(key)
        ledger = _LEDGER_KEY.fullmatch(key)
        if match is not None:
            resolved = self.root / match["owner"] / f"{match['name']}.{match['kind']}"
        elif ledger is not None:
            resolved = self.root / LEDGER_PREFIX / f"{ledger['name']}.json"
        else:
            raise StorageError("object key has an unexpected form")
        if self.root not in resolved.resolve().parents:
            raise StorageError("object key leaves the storage directory")
        return resolved

    def put(self, key: str, data: bytes, content_type: str) -> None:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_bytes(data)
            temporary.replace(target)
        except OSError as error:
            with contextlib.suppress(OSError):
                temporary.unlink()
            raise StorageError(f"writing an object failed: {error.strerror}") from error

    def get(self, key: str, max_bytes: int) -> bytes:
        target = self.path(key)
        try:
            with target.open("rb") as stream:
                data = stream.read(max_bytes + 1)
        except FileNotFoundError as error:
            raise ObjectMissing("the object does not exist") from error
        if len(data) > max_bytes:
            raise ObjectTooLarge("the object is larger than allowed")
        return data

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def copy(self, source: str, target: str) -> None:
        origin = self.path(source)
        try:
            data = origin.read_bytes()
        except FileNotFoundError as error:
            raise ObjectMissing("the object does not exist") from error
        except OSError as error:
            raise StorageError(f"reading an object failed: {error.strerror}") from error
        self.put(target, data, "application/octet-stream")

    def delete(self, keys: Sequence[str]) -> None:
        for key in keys:
            with contextlib.suppress(FileNotFoundError):
                self.path(key).unlink()

    def remove_owner_directory(self, owner_id: int) -> None:
        with contextlib.suppress(OSError):
            (self.root / str(int(owner_id))).rmdir()

    def list_objects(self) -> Iterator[StoredObject]:
        if not self.root.is_dir():
            return
        for owner_dir in self.root.iterdir():
            if not owner_dir.is_dir() or not owner_dir.name.isdigit():
                continue
            for entry in owner_dir.iterdir():
                key = f"{owner_dir.name}/{entry.name}"
                if entry.is_file() and _KEY.fullmatch(key):
                    modified = dt.datetime.fromtimestamp(entry.stat().st_mtime, dt.UTC)
                    yield StoredObject(key, modified)

    def list_ledger(self) -> Iterator[StoredObject]:
        directory = self.root / LEDGER_PREFIX
        if not directory.is_dir():
            return
        for entry in directory.iterdir():
            key = f"{LEDGER_PREFIX}/{entry.name}"
            if entry.is_file() and _LEDGER_KEY.fullmatch(key):
                modified = dt.datetime.fromtimestamp(entry.stat().st_mtime, dt.UTC)
                yield StoredObject(key, modified)

    # --- signed URLs for the local-only api endpoint ---------------------------------------

    def _sign(self, payload: dict[str, object]) -> str:
        body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
        mac = hmac.new(self._signing_key, body.encode("ascii"), hashlib.sha256).digest()
        return f"{body}.{_b64(mac)}"

    def _request(
        self, operation: str, key: str, expires_in: dt.timedelta, extra: dict[str, object]
    ) -> tuple[str, dt.datetime]:
        check_key(key)
        expires_at = (dt.datetime.now(dt.UTC) + expires_in).replace(microsecond=0)
        token = self._sign(
            {"op": operation, "key": key, "exp": int(expires_at.timestamp()), **extra}
        )
        return f"{LOCAL_STORAGE_PATH}{token}", expires_at

    def signed_upload(
        self, key: str, *, content_type: str, max_bytes: int, expires_in: dt.timedelta
    ) -> SignedRequest:
        url, expires_at = self._request(
            "put", key, expires_in, {"max": max_bytes, "type": content_type}
        )
        return SignedRequest(url, "PUT", {"Content-Type": content_type}, expires_at)

    def signed_download(
        self, key: str, *, filename: str, content_type: str, expires_in: dt.timedelta
    ) -> SignedRequest:
        url, expires_at = self._request(
            "get", key, expires_in, {"type": content_type, "name": filename}
        )
        return SignedRequest(url, "GET", {}, expires_at)

    def verify(self, token: str, operation: str, now: dt.datetime) -> LocalGrant:
        """The grant a local signed URL carries; InvalidSignature if it is not valid now."""
        body, separator, mac = token.partition(".")
        if not separator:
            raise InvalidSignature("the signed URL is malformed")
        try:
            expected = hmac.new(self._signing_key, body.encode("ascii"), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _unb64(mac)):
                raise InvalidSignature("the signed URL does not verify")
            payload = json.loads(_unb64(body))
        except (ValueError, UnicodeEncodeError) as error:
            raise InvalidSignature("the signed URL is malformed") from error
        if not isinstance(payload, dict) or payload.get("op") != operation:
            raise InvalidSignature("the signed URL is for another operation")
        if int(payload.get("exp", 0)) < now.timestamp():
            raise InvalidSignature("the signed URL has expired")
        return LocalGrant(
            operation=operation,
            key=check_key(str(payload["key"])),
            max_bytes=int(payload.get("max", 0)),
            content_type=str(payload.get("type", "application/octet-stream")),
            filename=str(payload["name"]) if "name" in payload else None,
        )


@dataclass
class Files:
    """Object side effects of one database transaction."""

    store: ObjectStore
    written: list[str] = field(default_factory=list)
    to_remove: list[str] = field(default_factory=list)

    def write(self, owner_id: int, data: bytes, kind: FileKind, content_type: str) -> str:
        key = new_key(owner_id, kind)
        self.store.put(key, data, content_type)
        self.written.append(key)
        return key

    def copy(self, source: str, owner_id: int, kind: FileKind) -> str:
        """Copy an uploaded object to a fresh key (removed again if the transaction fails)."""
        key = new_key(owner_id, kind)
        self.store.copy(source, key)
        self.written.append(key)
        return key

    def remove_after_commit(self, keys: Iterable[str]) -> None:
        self.to_remove.extend(keys)


@contextmanager
def unit_of_work(session: Session, store: ObjectStore) -> Iterator[Files]:
    """Commit the session on success and apply object changes to match.

    On any exception the session is rolled back and objects written inside the
    block are removed. After a successful commit, objects of deleted rows are
    removed; a failure there leaves an orphan for `sweep_orphan_objects`.
    """
    files = Files(store)
    try:
        yield files
        session.commit()
    except BaseException:
        session.rollback()
        with contextlib.suppress(StorageError, OSError):
            store.delete(files.written)
        raise
    with contextlib.suppress(StorageError, OSError):
        if files.to_remove:
            store.delete(sorted(set(files.to_remove)))

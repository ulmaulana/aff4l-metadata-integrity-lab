"""The erasure ledger: account deletions that must survive a database restore.

A database dump taken before an account was deleted brings the account back
when it is restored, and the purge cannot see a deletion it has no row for.
So every deletion request is also written outside the database, as one object
in the store under the reserved prefix:

    erasure-ledger/<HMAC-SHA256 of "user:<id>:<created_at>">.json   {"requested_at": "<ISO 8601>"}

The identity is the account's id and creation time (ISO 8601, UTC, with
microseconds): both are fixed for the life of an account and come back
unchanged with a restored row, while a later account never has both, even
when it reuses a freed username or id. The object holds the request time
only: no username, no display name. The name is a keyed hash
(`ledger_hmac_key`, derived from COVERAGE_INTERNAL_SECRET), so someone who can
list the bucket cannot test guessed accounts against it. Rotating the secret
orphans the entries written under the old one: rotate it only while the
ledger is empty (no deletion in the last 8 days), or re-key the entries in the
same step. Without the secret (local development and the presentation) a
fixed local key is used. `apply_ledger` (part of `purge_deleted_accounts`)
marks for deletion every account whose hashed identity is in the ledger.
Entries older than 8 days are removed, one day longer than backups are kept
(7 days).
"""

import datetime as dt
import hashlib
import hmac
import json
from dataclasses import dataclass

from sqlmodel import Session, col, select

from coverage_db.models import User
from coverage_db.storage import ObjectStore, StorageError, ledger_hash, ledger_key

LEDGER_RETENTION = dt.timedelta(days=8)
ENTRY_LIMIT = 4096
LOCAL_LEDGER_KEY = b"coverage erasure ledger: local key without COVERAGE_INTERNAL_SECRET"


def ledger_hmac_key(internal_secret: str | None) -> bytes:
    """The ledger's HMAC key: derived from COVERAGE_INTERNAL_SECRET, else the local key."""
    if not internal_secret:
        return LOCAL_LEDGER_KEY
    return hashlib.sha256(b"coverage erasure ledger\0" + internal_secret.encode("utf-8")).digest()


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    entry_hash: str
    requested_at: dt.datetime


def account_identity(user_id: int, created_at: dt.datetime) -> str:
    """`user:<id>:<created_at>`: the immutable identity of one account."""
    created = created_at.astimezone(dt.UTC).isoformat(timespec="microseconds")
    return f"user:{user_id}:{created}"


def account_hash(user_id: int, created_at: dt.datetime, key: bytes) -> str:
    """HMAC-SHA256 hex of the account identity, the only identifier the ledger keeps."""
    message = account_identity(user_id, created_at).encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def record_erasure(
    store: ObjectStore,
    hmac_key: bytes,
    user_id: int,
    created_at: dt.datetime,
    now: dt.datetime,
) -> str:
    """Write the ledger entry of one deletion request; returns its key."""
    key = ledger_key(account_hash(user_id, created_at, hmac_key))
    body = json.dumps({"requested_at": now.astimezone(dt.UTC).isoformat()}).encode()
    store.delete([key])  # a repeated request replaces the earlier entry
    store.put(key, body, "application/json")
    return key


def ledger_entries(store: ObjectStore) -> list[LedgerEntry]:
    """Every readable ledger entry; unreadable objects are skipped, never trusted."""
    entries: list[LedgerEntry] = []
    for stored in store.list_ledger():
        entry_hash = ledger_hash(stored.key)
        if entry_hash is None:
            continue
        try:
            payload = json.loads(store.get(stored.key, max_bytes=ENTRY_LIMIT))
            requested_at = dt.datetime.fromisoformat(str(payload["requested_at"]))
        except (StorageError, ValueError, KeyError, TypeError):
            continue
        if requested_at.tzinfo is None:
            continue
        entries.append(LedgerEntry(entry_hash, requested_at))
    return entries


def apply_ledger(
    session: Session, store: ObjectStore, now: dt.datetime, hmac_key: bytes
) -> list[int]:
    """Mark for deletion every existing account the ledger lists; the caller purges them."""
    entries = {entry.entry_hash: entry for entry in ledger_entries(store)}
    if not entries:
        return []
    marked: list[int] = []
    for user in session.exec(
        select(User).where(col(User.deleted_at).is_(None), col(User.is_system).is_(False))
    ).all():
        if account_hash(user.id, user.created_at, hmac_key) not in entries:
            continue
        user.deleted_at = now
        session.add(user)
        marked.append(user.id)
    session.commit()
    return marked


def prune_ledger(store: ObjectStore, now: dt.datetime) -> int:
    """Remove entries older than the retention; returns how many were removed."""
    old = [
        ledger_key(entry.entry_hash)
        for entry in ledger_entries(store)
        if entry.requested_at < now - LEDGER_RETENTION
    ]
    removed = 0
    for key in old:  # one failing object does not keep the others
        try:
            store.delete([key])
        except StorageError:
            continue
        removed += 1
    return removed

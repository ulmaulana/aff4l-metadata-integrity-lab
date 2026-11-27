"""The erasure ledger: account deletions that must survive a database restore.

A database dump taken before an account was deleted brings the account back
when it is restored, and the purge cannot see a deletion it has no row for.
So every deletion request is also written outside the database, as one object
in the store under the reserved prefix:

    erasure-ledger/<sha256 of "provider:subject">.json   {"requested_at": "<ISO 8601>"}

The object holds the request time only: no email, no display name, no id of
this database. `apply_ledger` (part of `purge_deleted_accounts`) marks for
deletion every account whose hashed `provider:subject` is in the ledger and
that already existed when the deletion was requested; an account created
afterwards (the person signed up again) is left alone. Entries older than
8 days are removed, one day longer than backups are kept (7 days).
"""

import datetime as dt
import hashlib
import json
from dataclasses import dataclass

from sqlmodel import Session, col, select

from coverage_db.enums import OAuthProvider
from coverage_db.models import User
from coverage_db.storage import ObjectStore, StorageError, ledger_hash, ledger_key

LEDGER_RETENTION = dt.timedelta(days=8)
ENTRY_LIMIT = 4096


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    entry_hash: str
    requested_at: dt.datetime


def subject_hash(provider: OAuthProvider, subject: str) -> str:
    """SHA-256 hex of `provider:subject`, the only identifier the ledger keeps."""
    return hashlib.sha256(f"{provider.value}:{subject}".encode()).hexdigest()


def record_erasure(
    store: ObjectStore, provider: OAuthProvider, subject: str, now: dt.datetime
) -> str:
    """Write the ledger entry of one deletion request; returns its key."""
    key = ledger_key(subject_hash(provider, subject))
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


def apply_ledger(session: Session, store: ObjectStore, now: dt.datetime) -> list[int]:
    """Mark for deletion every existing account the ledger lists; the caller purges them."""
    entries = {entry.entry_hash: entry for entry in ledger_entries(store)}
    if not entries:
        return []
    marked: list[int] = []
    for user in session.exec(
        select(User).where(
            col(User.deleted_at).is_(None), col(User.provider) != OAuthProvider.SYSTEM
        )
    ).all():
        entry = entries.get(subject_hash(user.provider, user.subject))
        if entry is None or user.created_at > entry.requested_at:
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
    if old:
        store.delete(old)
    return len(old)

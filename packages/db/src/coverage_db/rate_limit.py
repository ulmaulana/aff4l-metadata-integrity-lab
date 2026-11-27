"""Per-address request limit kept in PostgreSQL (PRD section 9: 120 per minute).

Serverless instances share no memory, so the counter lives in the database:
one upsert per request on a fixed one-minute window. The address is stored
only as an HMAC under a server-side key, never in clear, and maintenance
deletes windows older than a few minutes.
"""

import datetime as dt
import hashlib
import hmac
from dataclasses import dataclass

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, col

from coverage_db.models import RateLimitWindow

WINDOW = dt.timedelta(minutes=1)
RETENTION = dt.timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class RateDecision:
    allowed: bool
    count: int
    retry_after_seconds: int


def address_hash(address: str, key: bytes) -> str:
    """The stored form of a client address: hex HMAC-SHA256 under a server-side key."""
    return hmac.new(key, address.encode("utf-8"), hashlib.sha256).hexdigest()


def window_start(now: dt.datetime) -> dt.datetime:
    return now.astimezone(dt.UTC).replace(second=0, microsecond=0)


def hit(session: Session, key_hash: str, now: dt.datetime, limit: int) -> RateDecision:
    """Count one request in the current window; the caller commits."""
    start = window_start(now)
    statement = (
        pg_insert(RateLimitWindow)
        .values(key_hash=key_hash, window_start=start, count=1)
        .on_conflict_do_update(
            index_elements=["key_hash", "window_start"],
            set_={"count": col(RateLimitWindow.count) + 1},
        )
        .returning(col(RateLimitWindow.count))
    )
    count = int(session.exec(statement).scalar_one())
    retry_after = max(1, int((start + WINDOW - now).total_seconds()) + 1)
    return RateDecision(allowed=count <= limit, count=count, retry_after_seconds=retry_after)


def purge_windows(session: Session, now: dt.datetime) -> int:
    """Delete windows older than the retention; the caller commits."""
    result = session.exec(
        delete(RateLimitWindow).where(col(RateLimitWindow.window_start) < now - RETENTION)
    )
    return int(result.rowcount or 0)

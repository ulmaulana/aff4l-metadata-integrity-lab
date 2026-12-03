"""Per-address request limit and auth throttle counters kept in PostgreSQL.

Serverless instances share no memory, so counters live in the database:
one upsert per request on a fixed window. Addresses and usernames are stored
only as HMACs under a server-side key, never in clear.
"""

import datetime as dt
import hashlib
import hmac
import ipaddress
from dataclasses import dataclass

from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import Session, col

from coverage_db.models import RateLimitWindow

WINDOW = dt.timedelta(minutes=1)
RETENTION = dt.timedelta(hours=2)


@dataclass(frozen=True, slots=True)
class RateDecision:
    allowed: bool
    count: int
    retry_after_seconds: int
    window_start: dt.datetime


def bucket_for(address: str) -> str:
    """Rate-limit bucket for a client address (IPv6 grouped by /64)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def address_hash(address: str, key: bytes) -> str:
    """The stored form of a client address: hex HMAC-SHA256 under a server-side key."""
    return hmac.new(key, address.encode("utf-8"), hashlib.sha256).hexdigest()


def scoped_hash(scope: str, value: str, key: bytes) -> str:
    """Hex HMAC-SHA256 for a named throttle scope and value."""
    message = f"{scope}\0{value}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def window_start(now: dt.datetime, window: dt.timedelta = WINDOW) -> dt.datetime:
    utc = now.astimezone(dt.UTC)
    seconds = int(window.total_seconds())
    floored = (int(utc.timestamp()) // seconds) * seconds
    return dt.datetime.fromtimestamp(floored, tz=dt.UTC)


def hit(
    session: Session,
    key_hash: str,
    now: dt.datetime,
    limit: int,
    window: dt.timedelta = WINDOW,
) -> RateDecision:
    """Count one request in the current window; the caller commits."""
    start = window_start(now, window)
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
    retry_after = max(1, int((start + window - now).total_seconds()) + 1)
    return RateDecision(
        allowed=count <= limit,
        count=count,
        retry_after_seconds=retry_after,
        window_start=start,
    )


def release(session: Session, key_hash: str, start: dt.datetime) -> None:
    """Decrement a counter (down to 0) when an auth attempt succeeds; the caller commits."""
    session.exec(
        update(RateLimitWindow)
        .where(
            col(RateLimitWindow.key_hash) == key_hash,
            col(RateLimitWindow.window_start) == start,
            col(RateLimitWindow.count) > 0,
        )
        .values(count=col(RateLimitWindow.count) - 1)
    )


def purge_windows(session: Session, now: dt.datetime) -> int:
    """Delete windows older than the retention; the caller commits."""
    result = session.exec(
        delete(RateLimitWindow).where(col(RateLimitWindow.window_start) < now - RETENTION)
    )
    return int(result.rowcount or 0)

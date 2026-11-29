"""Request and attempt counters kept in PostgreSQL (PRD section 9, ADR 0007).

Serverless instances share no memory, so the counters live in the database:
one upsert per counted event on a fixed window aligned to UTC. The per-address
request limit (120 per minute) uses one-minute windows; the sign-in and
registration throttles use longer ones, at most `LONGEST_WINDOW`. What is
counted (an address, a username) is stored only as an HMAC under a
server-side key, never in clear, and each kind of counter hashes its own
scope with it, so counters of different kinds never share a row. Maintenance
deletes windows once even the longest has ended.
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
LONGEST_WINDOW = dt.timedelta(hours=1)
RETENTION = LONGEST_WINDOW + dt.timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class RateDecision:
    allowed: bool
    count: int
    retry_after_seconds: int
    window_start: dt.datetime
    """The window this event was counted in (for `release`)."""


def bucket_for(address: str) -> str:
    """The rate-limit bucket of a client address: the address itself, or its /64 for IPv6.

    One IPv6 subscriber usually controls a whole /64, so counting single
    addresses would let one client spread its requests over many of them.
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.IPv6Network((ip, 64), strict=False))
    return str(ip)


def address_hash(address: str, key: bytes) -> str:
    """The stored form of a client address: hex HMAC-SHA256 under a server-side key."""
    return hmac.new(key, address.encode("utf-8"), hashlib.sha256).hexdigest()


def scoped_hash(scope: str, value: str, key: bytes) -> str:
    """The stored form of a value counted by one kind of counter, e.g. a username."""
    message = f"{scope}\0{value}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _window_seconds(window: dt.timedelta) -> int:
    seconds = int(window.total_seconds())
    if seconds < 1 or dt.timedelta(seconds=seconds) != window or window > LONGEST_WINDOW:
        raise ValueError("a window is a whole number of seconds up to LONGEST_WINDOW")
    return seconds


def window_start(now: dt.datetime, window: dt.timedelta = WINDOW) -> dt.datetime:
    """The start of the window `now` falls in; windows are aligned to the UTC epoch."""
    seconds = _window_seconds(window)
    instant = now.astimezone(dt.UTC).replace(microsecond=0)
    elapsed = int(instant.timestamp())
    return dt.datetime.fromtimestamp(elapsed - elapsed % seconds, dt.UTC)


def hit(
    session: Session,
    key_hash: str,
    now: dt.datetime,
    limit: int,
    window: dt.timedelta = WINDOW,
) -> RateDecision:
    """Count one event in the current window; the caller commits."""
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
    """Take back one counted event (an attempt that turned out not to count); the caller
    commits."""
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

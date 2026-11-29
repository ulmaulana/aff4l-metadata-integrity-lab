"""Throttles for registration, sign-in and password changes (PRD F1, ADR 0007).

The counters live in `rate_limit_window` (coverage_db.rate_limit), keyed by
HMACs under the api's rate-limit key, so neither usernames nor addresses are
stored in clear. A client address counts by its rate-limit bucket (an IPv6
address by its /64).

- Registration: at most `registrations_per_hour` attempts per address in one
  clock hour. An attempt counts once its username and password pass the
  rules, whether the account is then created or the username is taken (so
  the limit also bounds probing for taken names).
- Sign-in and password change: failed attempts per username and per address,
  in fixed windows of `failure_window`. Every attempt is counted before the
  password is checked, and given back when it succeeds, so concurrent
  attempts cannot pass the limit. Over either limit the request gets 429
  `too_many_attempts` with Retry-After until its window ends. Nothing is
  locked for longer than that.
"""

import datetime as dt
from dataclasses import dataclass, field

from sqlmodel import Session

from coverage_api.errors import ApiError
from coverage_db import rate_limit

REGISTRATION_WINDOW = dt.timedelta(hours=1)

REGISTER_SCOPE = "register-address"
FAILURE_USERNAME_SCOPE = "sign-in-username"
FAILURE_ADDRESS_SCOPE = "sign-in-address"


@dataclass(frozen=True, slots=True)
class AuthLimits:
    registrations_per_hour: int = 5
    failures_per_username: int = 10
    failures_per_address: int = 30
    failure_window: dt.timedelta = dt.timedelta(minutes=15)


DEFAULT_AUTH_LIMITS = AuthLimits()


@dataclass(frozen=True, slots=True)
class Counted:
    """The counters one attempt was counted in, and the wait when it is over a limit."""

    counters: tuple[tuple[str, dt.datetime], ...] = field(default_factory=tuple)
    retry_after: int | None = None

    @property
    def allowed(self) -> bool:
        return self.retry_after is None


def _count(
    db: Session, entries: list[tuple[str, int]], now: dt.datetime, window: dt.timedelta
) -> Counted:
    counters: list[tuple[str, dt.datetime]] = []
    waits: list[int] = []
    for key_hash, limit in entries:
        decision = rate_limit.hit(db, key_hash, now, limit, window)
        counters.append((key_hash, decision.window_start))
        if not decision.allowed:
            waits.append(decision.retry_after_seconds)
    return Counted(tuple(counters), max(waits) if waits else None)


def count_registration(
    db: Session, key: bytes, address: str, now: dt.datetime, limits: AuthLimits
) -> Counted:
    """Count one registration attempt from a client address; the caller commits."""
    bucket = rate_limit.bucket_for(address)
    entry = (rate_limit.scoped_hash(REGISTER_SCOPE, bucket, key), limits.registrations_per_hour)
    return _count(db, [entry], now, REGISTRATION_WINDOW)


def count_password_attempt(
    db: Session, key: bytes, *, username: str, address: str, now: dt.datetime, limits: AuthLimits
) -> Counted:
    """Count one sign-in or password-change attempt; the caller commits.

    `username` is the lower-cased name given, valid or not, so attempts on a
    name that does not exist are counted like any other.
    """
    bucket = rate_limit.bucket_for(address)
    entries = [
        (
            rate_limit.scoped_hash(FAILURE_USERNAME_SCOPE, username, key),
            limits.failures_per_username,
        ),
        (rate_limit.scoped_hash(FAILURE_ADDRESS_SCOPE, bucket, key), limits.failures_per_address),
    ]
    return _count(db, entries, now, limits.failure_window)


def give_back(db: Session, counted: Counted) -> None:
    """Take back the counts of an attempt that succeeded; the caller commits."""
    for key_hash, start in counted.counters:
        rate_limit.release(db, key_hash, start)


def too_many_attempts(counted: Counted, step: str) -> ApiError:
    """429 `too_many_attempts` with Retry-After: the seconds until the window ends."""
    wait = max(1, int(counted.retry_after or 1))
    minutes = -(-wait // 60)
    unit = "minute" if minutes == 1 else "minutes"
    return ApiError(
        429,
        "too_many_attempts",
        f"{step} paused: too many attempts. Try again in {minutes} {unit}.",
        headers={"Retry-After": str(wait)},
    )

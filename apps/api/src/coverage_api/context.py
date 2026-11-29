"""Everything the API needs at run time, built once per application instance.

Building the context opens no connection: `coverage_api.main:app` is importable
without a database (Vercel imports it before the first request). Tests build
their own context with a schema of their own and a local object store.
"""

import datetime as dt
import hashlib
import secrets
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

import httpx
import procrastinate
from fastapi import Request
from sqlalchemy import Engine
from sqlmodel import Session

from coverage_api.cookies import Cookies
from coverage_api.supabase_storage import SupabaseObjectStore
from coverage_api.throttle import DEFAULT_AUTH_LIMITS, AuthLimits
from coverage_core.adapters import registry
from coverage_core.adapters.base import VerifierAdapter
from coverage_db.engine import create_db_engine
from coverage_db.erasure import ledger_hmac_key
from coverage_db.queue import ProcrastinateDeferrer, RunDeferrer, create_app
from coverage_db.quotas import DEFAULT_QUOTAS, QuotaLimits
from coverage_db.settings import ApiSettings, StorageBackend
from coverage_db.storage import LocalObjectStore, ObjectStore

RATE_LIMIT_PER_MINUTE = 120


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def create_store(
    settings: ApiSettings, transport: httpx.BaseTransport | None = None
) -> ObjectStore:
    """The object store COVERAGE_STORAGE_BACKEND selects."""
    if settings.storage_backend is StorageBackend.SUPABASE:
        if settings.supabase_url is None or settings.supabase_service_key is None:
            raise ValueError("the supabase storage backend needs its URL and service key")
        return SupabaseObjectStore(
            settings.supabase_url,
            settings.supabase_service_key.get_secret_value(),
            settings.storage_bucket,
            transport=transport,
        )
    if settings.storage_dir is None:
        raise ValueError("the local storage backend needs COVERAGE_STORAGE_DIR")
    return LocalObjectStore(settings.storage_dir)


def _rate_limit_key(settings: ApiSettings) -> bytes:
    """Key for the stored address hashes, derived from the internal secret when set.

    Without the secret (local development) a per-process random key is used,
    which only means counters restart with the process.
    """
    if settings.internal_secret is None:
        return secrets.token_bytes(32)
    secret = settings.internal_secret.get_secret_value().encode("utf-8")
    return hashlib.sha256(b"coverage rate limit\0" + secret).digest()


@dataclass
class ApiContext:
    settings: ApiSettings
    engine: Engine
    store: ObjectStore
    deferrer: RunDeferrer
    queue_app_factory: Callable[[], procrastinate.App]
    adapters: Callable[[], Mapping[str, VerifierAdapter]] = registry
    clock: Callable[[], dt.datetime] = utcnow
    rate_limit_per_minute: int = RATE_LIMIT_PER_MINUTE
    auth_limits: AuthLimits = DEFAULT_AUTH_LIMITS
    quotas: QuotaLimits = field(default_factory=lambda: DEFAULT_QUOTAS)
    rate_limit_key: bytes = field(default_factory=lambda: secrets.token_bytes(32))

    @classmethod
    def from_settings(cls, settings: ApiSettings) -> "ApiContext":
        """The production context. Nothing connects until the first request."""
        url, schema = settings.database_url, settings.database_schema
        return cls(
            settings=settings,
            engine=create_db_engine(url, schema),
            store=create_store(settings),
            deferrer=ProcrastinateDeferrer(create_app(url, schema)),
            queue_app_factory=lambda: create_app(url, schema),
            rate_limit_key=_rate_limit_key(settings),
        )

    @property
    def cookies(self) -> Cookies:
        return Cookies()

    @property
    def ledger_key(self) -> bytes:
        """HMAC key of the erasure ledger (coverage_db.erasure), from the internal secret."""
        secret = self.settings.internal_secret
        return ledger_hmac_key(secret.get_secret_value() if secret else None)

    def now(self) -> dt.datetime:
        return self.clock()


def get_context(request: Request) -> ApiContext:
    context: ApiContext = request.app.state.context
    return context


def get_db(request: Request) -> Iterator[Session]:
    """A database session per request; routes commit explicitly."""
    with Session(get_context(request).engine, expire_on_commit=False) as session:
        yield session

"""Configuration from environment variables with the COVERAGE_ prefix.

Hosting follows docs/adr/0005-hosting.md: the web and the api share one Vercel
origin (COVERAGE_PUBLIC_URL), PostgreSQL is Supabase, container files live in
Supabase Storage (or a local directory in development, tests and the Windows
presentation). Each component loads only what it needs:

- `DatabaseSettings` (Alembic migrations): COVERAGE_DATABASE_URL,
  COVERAGE_ADMIN_DATABASE_URL, COVERAGE_DATABASE_SCHEMA.
- `ApiSettings` (the api function, its management commands): everything.

COVERAGE_DATABASE_URL is the api's connection: in production Supabase's
transaction pooler (port 6543). COVERAGE_ADMIN_DATABASE_URL, when set, is
used by migrations instead: Supabase's session pooler (port 5432). Both may be
written as `postgresql+psycopg://` or `postgresql://`. Every lab table and the
Procrastinate queue live in COVERAGE_DATABASE_SCHEMA (default `coverage`,
never `public`). COVERAGE_TEST_DATABASE_URL is read by coverage_db.testing
only; COVERAGE_OPENSSL by coverage_core.

Values come from the process environment and, in development, from a `.env`
file in the working directory (git-ignored). Nothing secret has a default.
"""

import functools
import re
from enum import StrEnum
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

from coverage_db.enums import OAuthProvider

LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
DEFAULT_SCHEMA = "coverage"
_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_HEADER_NAME = re.compile(r"^[a-z0-9-]{1,64}$")
_BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,62}$")
_ACCEPTED_DRIVERS = frozenset({"postgresql", "postgres", "postgresql+psycopg"})

_CONFIG = SettingsConfigDict(
    env_prefix="COVERAGE_",
    env_file=".env",
    env_file_encoding="utf-8",
    extra="ignore",
)


class SettingsError(ValueError):
    """A configuration value is missing or malformed."""


class StorageBackend(StrEnum):
    LOCAL = "local"
    """A directory (COVERAGE_STORAGE_DIR): development, tests, the Windows presentation."""
    SUPABASE = "supabase"
    """Supabase Storage, private bucket COVERAGE_STORAGE_BUCKET: production."""


def sqlalchemy_url(url: str) -> URL:
    """The URL with the psycopg 3 driver SQLAlchemy needs."""
    parsed = make_url(url)
    if parsed.drivername not in _ACCEPTED_DRIVERS:
        raise SettingsError(
            f"database URL must use postgresql or postgresql+psycopg, not {parsed.drivername}"
        )
    return parsed.set(drivername="postgresql+psycopg")


def libpq_url(url: str) -> str:
    """The same URL in libpq form (`+psycopg` removed), for psycopg and Procrastinate."""
    return sqlalchemy_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def normalize_origin(url: str) -> str:
    """scheme://host[:port] of a URL, lowercased, without a trailing slash or path."""
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("public URL must be an absolute http or https URL")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise ValueError("public URL must be an origin without a path, query or fragment")
    return f"{parts.scheme}://{parts.netloc}".lower()


def check_schema_name(value: str) -> str:
    """A lowercase PostgreSQL identifier that is safe to quote into DDL; never `public`."""
    if not _SCHEMA_NAME.fullmatch(value) or value == "public" or value.startswith("pg_"):
        raise ValueError("database schema must be a lowercase identifier other than public")
    return value


def parse_admin_subjects(value: str) -> frozenset[tuple[OAuthProvider, str]]:
    """Parse `github:123,google:456` into (provider, subject) pairs."""
    pairs: set[tuple[OAuthProvider, str]] = set()
    for raw in value.split(","):
        entry = raw.strip()
        if not entry:
            continue
        provider, separator, subject = entry.partition(":")
        if not separator or not subject:
            raise ValueError(f"admin subject {entry!r} is not provider:subject")
        try:
            parsed = OAuthProvider(provider)
        except ValueError:
            raise ValueError(f"admin subject {entry!r} names an unknown provider") from None
        if parsed is OAuthProvider.SYSTEM:
            raise ValueError("the system provider cannot hold the admin role")
        pairs.add((parsed, subject))
    return frozenset(pairs)


class DatabaseSettings(BaseSettings):
    """What the migrations need."""

    model_config = _CONFIG

    database_url: str
    """The api's PostgreSQL URL (Supabase transaction pooler in production)."""

    admin_database_url: str | None = None
    """URL for migrations (Supabase session pooler); COVERAGE_DATABASE_URL when unset."""

    database_schema: str = DEFAULT_SCHEMA
    """Schema of every lab table and of the job queue. Leave unset outside tests."""

    @field_validator("database_schema")
    @classmethod
    def _check_schema(cls, value: str) -> str:
        return check_schema_name(value)

    @field_validator("database_url", "admin_database_url")
    @classmethod
    def _check_database_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        sqlalchemy_url(value)
        return value

    @property
    def migration_url(self) -> str:
        return self.admin_database_url or self.database_url


class ApiSettings(DatabaseSettings):
    """What the api function and its management commands need."""

    model_config = _CONFIG

    public_url: str
    """Origin of the site and its api, e.g. https://lab.example.org or http://localhost:4173."""

    storage_backend: StorageBackend = StorageBackend.LOCAL
    storage_dir: Path | None = None
    """Directory of the local storage backend."""
    supabase_url: str | None = None
    """Project URL of the Supabase storage backend, e.g. https://<ref>.supabase.co."""
    supabase_service_key: SecretStr | None = None
    storage_bucket: str = "containers"

    internal_secret: SecretStr | None = None
    """Value of X-Coverage-Internal-Secret for /api/internal/*; unset disables them."""

    trusted_ip_header: str | None = None
    """Header the platform sets to the client address (x-real-ip on Vercel);
    unset means the socket peer address, as in local development."""

    process_budget_seconds: float = 25.0
    """Time budget of one queue-processing batch, well inside the function's limit."""

    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None

    admin_subjects: str = ""
    """Comma-separated provider:subject pairs that hold the admin role."""

    log_level: str = "INFO"

    @field_validator("log_level")
    @classmethod
    def _check_log_level(cls, value: str) -> str:
        upper = value.strip().upper()
        if upper not in LOG_LEVELS:
            raise ValueError(f"log level must be one of {sorted(LOG_LEVELS)}")
        return upper

    @field_validator("admin_subjects")
    @classmethod
    def _check_admin_subjects(cls, value: str) -> str:
        parse_admin_subjects(value)
        return value

    @field_validator("public_url")
    @classmethod
    def _check_origin(cls, value: str) -> str:
        return normalize_origin(value)

    @field_validator("supabase_url")
    @classmethod
    def _check_supabase_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parts = urlsplit(value.strip())
        if parts.scheme != "https" or not parts.netloc or parts.path not in {"", "/"}:
            raise ValueError("Supabase URL must be https://<project>.supabase.co")
        return f"https://{parts.netloc}".lower()

    @field_validator("storage_bucket")
    @classmethod
    def _check_bucket(cls, value: str) -> str:
        if not _BUCKET_NAME.fullmatch(value):
            raise ValueError("storage bucket must be a lowercase bucket name")
        return value

    @field_validator("trusted_ip_header")
    @classmethod
    def _check_ip_header(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        header = value.strip().lower()
        if not _HEADER_NAME.fullmatch(header):
            raise ValueError("trusted IP header must be a header name such as x-real-ip")
        return header

    @field_validator("process_budget_seconds")
    @classmethod
    def _check_budget(cls, value: float) -> float:
        if not 1 <= value <= 280:
            raise ValueError("process budget must be between 1 and 280 seconds")
        return value

    @model_validator(mode="after")
    def _check_storage(self) -> Self:
        if self.storage_backend is StorageBackend.LOCAL and self.storage_dir is None:
            raise ValueError("COVERAGE_STORAGE_DIR is required for the local storage backend")
        if self.storage_backend is StorageBackend.SUPABASE and (
            self.supabase_url is None or self.supabase_service_key is None
        ):
            raise ValueError(
                "COVERAGE_SUPABASE_URL and COVERAGE_SUPABASE_SERVICE_KEY are required for the "
                "supabase storage backend"
            )
        return self

    @property
    def admin_subject_set(self) -> frozenset[tuple[OAuthProvider, str]]:
        return parse_admin_subjects(self.admin_subjects)


# Values come from the environment, which mypy cannot see; hence the ignores.


@functools.cache
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()  # type: ignore[call-arg]


@functools.cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()  # type: ignore[call-arg]

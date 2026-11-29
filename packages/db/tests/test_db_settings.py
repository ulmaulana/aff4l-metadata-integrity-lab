from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from coverage_db.engine import connection_options, libpq_url, sqlalchemy_url
from coverage_db.settings import (
    ApiSettings,
    DatabaseSettings,
    SettingsError,
    StorageBackend,
    check_schema_name,
    normalize_origin,
)
from coverage_db.tokens import hash_token, new_token, tokens_equal

VARIABLES = (
    "DATABASE_URL",
    "ADMIN_DATABASE_URL",
    "DATABASE_SCHEMA",
    "PUBLIC_URL",
    "STORAGE_BACKEND",
    "STORAGE_DIR",
    "SUPABASE_URL",
    "SUPABASE_SERVICE_KEY",
    "STORAGE_BUCKET",
    "INTERNAL_SECRET",
    "TRUSTED_IP_HEADER",
)


@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    monkeypatch.chdir(tmp_path)  # no .env file in the working directory
    for name in VARIABLES:
        monkeypatch.delenv(f"COVERAGE_{name}", raising=False)
    return monkeypatch


def test_api_settings_from_the_environment(
    clean_environment: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env = clean_environment
    env.setenv("COVERAGE_DATABASE_URL", "postgresql+psycopg://lab:s%40cret@pooler.test:6543/db")
    env.setenv("COVERAGE_ADMIN_DATABASE_URL", "postgresql+psycopg://lab:x@pooler.test:5432/db")
    env.setenv("COVERAGE_PUBLIC_URL", "https://Coverage.Example.org/")
    env.setenv("COVERAGE_STORAGE_BACKEND", "supabase")
    env.setenv("COVERAGE_SUPABASE_URL", "https://abc.supabase.co/")
    env.setenv("COVERAGE_SUPABASE_SERVICE_KEY", "not-a-real-key")
    env.setenv("COVERAGE_INTERNAL_SECRET", "not-a-real-secret")
    env.setenv("COVERAGE_TRUSTED_IP_HEADER", "X-Real-IP")
    # Settings of the OAuth sign-in that ADR 0007 removed are ignored if left behind.
    env.setenv("COVERAGE_ADMIN_SUBJECTS", "github:42, google:abc")
    env.setenv("COVERAGE_GITHUB_CLIENT_SECRET", "not-a-real-oauth-secret")
    settings = ApiSettings()  # type: ignore[call-arg]
    assert settings.public_url == "https://coverage.example.org"
    assert settings.storage_backend is StorageBackend.SUPABASE
    assert settings.supabase_url == "https://abc.supabase.co"
    assert settings.storage_bucket == "containers"
    assert settings.trusted_ip_header == "x-real-ip"
    assert settings.migration_url.endswith(":5432/db")
    assert settings.database_schema == "coverage"
    assert not hasattr(settings, "admin_subjects")
    assert not hasattr(settings, "github_client_secret")
    assert "not-a-real" not in repr(settings)


def test_migrations_fall_back_to_the_api_url(clean_environment: pytest.MonkeyPatch) -> None:
    clean_environment.setenv("COVERAGE_DATABASE_URL", "postgresql://lab@127.0.0.1/coverage")
    settings = DatabaseSettings()  # type: ignore[call-arg]
    assert settings.migration_url == "postgresql://lab@127.0.0.1/coverage"


def test_each_storage_backend_needs_its_settings(
    clean_environment: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    base: dict[str, Any] = {
        "database_url": "postgresql://lab@127.0.0.1/coverage",
        "public_url": "http://localhost:4173",
    }
    with pytest.raises(ValidationError):
        ApiSettings(**base)  # local backend without a directory
    assert ApiSettings(**base, storage_dir=tmp_path).storage_backend is StorageBackend.LOCAL
    with pytest.raises(ValidationError):
        ApiSettings(
            **base,
            storage_backend=StorageBackend.SUPABASE,
            supabase_url="https://a.supabase.co",
        )
    with pytest.raises(ValidationError):
        ApiSettings(**base, storage_dir=tmp_path, supabase_url="http://a.supabase.co")
    with pytest.raises(ValidationError):
        ApiSettings(**base, storage_dir=tmp_path, storage_bucket="Bad Bucket")


def test_database_url_must_be_postgresql(clean_environment: pytest.MonkeyPatch) -> None:
    clean_environment.setenv("COVERAGE_DATABASE_URL", "sqlite:///coverage.db")
    with pytest.raises(ValidationError):
        DatabaseSettings()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "value",
    ["coverage.example.org", "ftp://example.org", "https://example.org/app", "https://e.org/?x=1"],
)
def test_public_url_must_be_an_origin(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_origin(value)


def test_public_url_keeps_the_port() -> None:
    assert normalize_origin("http://localhost:4173") == "http://localhost:4173"


@pytest.mark.parametrize("value", ["public", "Coverage", "pg_temp", "x-y", "a" * 64, ""])
def test_database_schema_must_be_a_private_identifier(value: str) -> None:
    with pytest.raises(ValueError):
        check_schema_name(value)


def test_database_urls_use_psycopg_for_sqlalchemy_and_libpq_for_procrastinate() -> None:
    url = "postgresql://user:p%40ss@db.example:6543/coverage"
    assert sqlalchemy_url(url).drivername == "postgresql+psycopg"
    assert libpq_url("postgresql+psycopg://user:p%40ss@db.example:6543/coverage") == url
    with pytest.raises(SettingsError):
        sqlalchemy_url("mysql://user@db/coverage")


def test_connections_carry_the_schema_and_prepare_nothing() -> None:
    assert connection_options("coverage") == {
        "options": "-c search_path=coverage",
        "prepare_threshold": None,
        "connect_timeout": 10,
    }
    with pytest.raises(ValueError):
        connection_options("public")


def test_tokens_have_full_entropy_and_are_stored_hashed() -> None:
    first, second = new_token(), new_token()
    assert first != second
    assert len(first) >= 43
    assert hash_token(first) != first
    assert len(hash_token(first)) == 64
    assert tokens_equal(first, first)
    assert not tokens_equal(first, second)


@pytest.mark.parametrize(
    ("value", "valid"), [("1", True), ("200", True), ("0.5", False), ("201", False)]
)
def test_the_processing_budget_stays_between_1_and_200_seconds(
    clean_environment: pytest.MonkeyPatch, tmp_path: Path, value: str, valid: bool
) -> None:
    env = clean_environment
    env.setenv("COVERAGE_DATABASE_URL", "postgresql+psycopg://lab@127.0.0.1:5432/db")
    env.setenv("COVERAGE_PUBLIC_URL", "https://lab.example.org")
    env.setenv("COVERAGE_STORAGE_DIR", str(tmp_path))
    env.setenv("COVERAGE_PROCESS_BUDGET_SECONDS", value)
    if valid:
        assert ApiSettings().process_budget_seconds == float(value)  # type: ignore[call-arg]
    else:
        with pytest.raises(ValidationError):
            ApiSettings()  # type: ignore[call-arg]

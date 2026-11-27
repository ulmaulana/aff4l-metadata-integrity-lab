"""Support for test suites that need PostgreSQL (COVERAGE_TEST_DATABASE_URL).

Each test session gets its own schema in the test database, migrated with the
real Alembic revisions (Procrastinate schema included), and drops it at the
end. Only CREATE privilege on the database is needed, and parallel CI jobs do
not see each other's tables.
"""

import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, pool, text

from coverage_db.engine import connection_options, sqlalchemy_url
from coverage_db.settings import check_schema_name

TEST_DATABASE_ENV: Final = "COVERAGE_TEST_DATABASE_URL"
SCRIPT_LOCATION: Final = "coverage_db:alembic"

APPLICATION_TABLES: Final = (
    "rate_limit_window",
    "pending_upload",
    "audit_event",
    "run_attachment",
    "share_link",
    "run",
    "run_set",
    "mutation",
    "verifier",
    "container",
    "oauth_state",
    "session",
    '"user"',
)
QUEUE_TABLES: Final = (
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_jobs",
    "procrastinate_workers",
)


def database_url_for_tests() -> str | None:
    """COVERAGE_TEST_DATABASE_URL, or None when database tests must be skipped."""
    value = os.environ.get(TEST_DATABASE_ENV, "").strip()
    return value or None


@dataclass(frozen=True, slots=True)
class TestDatabase:
    """A migrated schema in the test database."""

    __test__ = False  # not a test class

    url: str
    schema: str


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", SCRIPT_LOCATION)
    return config


def upgrade(url: str, schema: str, revision: str = "head") -> None:
    """Apply the migrations to one schema of the database the URL points at."""
    engine = create_engine(
        sqlalchemy_url(url),
        poolclass=pool.NullPool,
        connect_args=connection_options(check_schema_name(schema)),
    )
    try:
        with engine.connect() as connection:
            config = alembic_config()
            config.attributes["connection"] = connection
            config.attributes["schema"] = check_schema_name(schema)
            command.upgrade(config, revision)
            connection.commit()
    finally:
        engine.dispose()


def drop_schema(url: str, schema: str) -> None:
    engine = create_engine(sqlalchemy_url(url), poolclass=pool.NullPool)
    try:
        with engine.begin() as connection:
            name = check_schema_name(schema)
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{name}" CASCADE'))
    finally:
        engine.dispose()


def new_test_schema() -> str:
    return f"coverage_test_{secrets.token_hex(6)}"


@contextmanager
def migrated_schema(base_url: str) -> Iterator[TestDatabase]:
    """A new, fully migrated schema; dropped afterwards (with the queue tables in it)."""
    schema = new_test_schema()
    try:
        upgrade(base_url, schema)
        yield TestDatabase(url=base_url, schema=schema)
    finally:
        drop_schema(base_url, schema)


def truncate_all(engine: Engine) -> None:
    """Empty every application and queue table between tests."""
    tables = ", ".join((*APPLICATION_TABLES, *QUEUE_TABLES))
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))

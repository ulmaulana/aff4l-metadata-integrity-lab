"""Database engine and URL handling for a serverless api (docs/adr/0005-hosting.md).

The api connects through Supabase's transaction pooler, so connections are
short-lived and carry no session state:

- no connection pool on the client side (each session opens and closes one
  connection; the pooler keeps the server connections);
- psycopg prepared statements are disabled (`prepare_threshold=None`);
- the schema comes from the libpq `options` startup parameter
  (`-c search_path=coverage`), never from a session-level SET;
- locks are transaction-scoped only (row locks, pg_advisory_xact_lock), and
  nothing LISTENs;
- a connection attempt gives up after CONNECT_TIMEOUT_SECONDS, so an
  unreachable database fails a request quickly instead of holding the function
  until the platform's limit.

The same settings work unchanged against a local PostgreSQL server.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final

from sqlalchemy import Engine, create_engine, pool
from sqlmodel import Session

from coverage_db.settings import DEFAULT_SCHEMA, check_schema_name, libpq_url, sqlalchemy_url

__all__ = [
    "CONNECT_TIMEOUT_SECONDS",
    "connection_options",
    "create_db_engine",
    "libpq_url",
    "session_scope",
    "sqlalchemy_url",
]


CONNECT_TIMEOUT_SECONDS: Final = 10


def connection_options(schema: str = DEFAULT_SCHEMA) -> dict[str, Any]:
    """psycopg connection arguments every lab connection uses."""
    return {
        "options": f"-c search_path={check_schema_name(schema)}",
        "prepare_threshold": None,
        "connect_timeout": CONNECT_TIMEOUT_SECONDS,
    }


def create_db_engine(url: str, schema: str = DEFAULT_SCHEMA) -> Engine:
    """An engine that opens one short connection per session, on the lab's schema."""
    return create_engine(
        sqlalchemy_url(url),
        poolclass=pool.NullPool,
        connect_args=connection_options(schema),
    )


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    """A session that is closed on exit. Commits are explicit."""
    with Session(engine, expire_on_commit=False) as session:
        yield session

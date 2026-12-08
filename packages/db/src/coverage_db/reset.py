"""Reset a local database to an empty state (`manage reset-db`).

For development and the Windows presentation (docs/operations/windows-demo.md).
`reset_database` empties every table of the lab's schema (the lab tables and
the Procrastinate queue), restarts the identity sequences and removes the
stored objects, while the schema itself and `alembic_version` stay, so the
database is at the same migration head afterwards.

The tables are read from the database, not listed here, so a table a later
migration adds is emptied too. Only the connection's schema (the lab's
`coverage` schema, set by `connection_options`) is touched; `public`,
`pg_*` and `information_schema` are refused. With `keep_users` the `user`
table stays (usernames, display names, password hashes, roles); sessions and
everything else are removed, so nobody stays signed in. The erasure ledger
lives in the object store and is kept with the accounts; a full reset removes
it.

Safety: unless `allow_remote` is true, the function refuses a target that is
not clearly local, in two steps. Before connecting, the URL must name exactly
localhost, 127.0.0.1 or ::1 and carry no `host`, `hostaddr`, `service` or
`servicefile` parameter, and the storage must be the local directory. Then,
on the connection that runs the TRUNCATE and before any other statement, the
address libpq actually connected to must be a loopback address (this covers
PGHOSTADDR, service files and the like) and the server must not be a Supabase
project (no `supabase_admin` role; this covers a tunnel to Supabase). The
check, the table list and the TRUNCATE run in one transaction, so a failure
leaves the data intact. Nothing here logs a URL, a username or file contents.
"""

import contextlib
import ipaddress
import logging
from dataclasses import dataclass
from typing import Final

import psycopg
from sqlalchemy import Connection, Engine, text

from coverage_db.storage import LEDGER_PREFIX, LocalObjectStore, ObjectStore

KEEP_ALWAYS: Final = frozenset({"alembic_version"})
"""Never emptied: the migration state."""
KEEP_WITH_USERS: Final = frozenset({"user"})
"""Also kept when `keep_users` is true."""
LOCAL_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})
REDIRECTING_PARAMETERS: Final = frozenset({"host", "hostaddr", "service", "servicefile"})
"""libpq URL parameters that can send the connection to a host the URL does not show."""
FOREIGN_SCHEMAS: Final = frozenset({"public", "information_schema"})
LOCK_TIMEOUT: Final = "10s"
SUPABASE_PROBE: Final = text(
    "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'supabase_admin')"
)

NOT_LOCAL: Final = (
    "the database is not on this machine (host must be localhost, 127.0.0.1 or ::1); "
    "a reset is for local development and the presentation only"
)

logger = logging.getLogger("coverage_db.reset")


class ResetRefused(Exception):
    """The reset was not carried out; the message says why and contains no secret."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class ResetReport:
    tables_cleared: int
    tables_kept: int
    objects_removed: int
    ledger_entries_removed: int
    kept_users: bool


def check_local_target(engine: Engine, store: ObjectStore) -> None:
    """Raise `ResetRefused` unless the URL names a local database and the storage is local."""
    host = (engine.url.host or "").lower()
    parameters = {key.lower() for key in engine.url.query}
    if host not in LOCAL_HOSTS or parameters & REDIRECTING_PARAMETERS:
        raise ResetRefused("not_local", NOT_LOCAL)
    if not isinstance(store, LocalObjectStore):
        raise ResetRefused(
            "not_local",
            "the storage is not the local directory backend; "
            "a reset is for local development and the presentation only",
        )


def is_loopback(address: str) -> bool:
    """True for an IPv4 or IPv6 loopback address; False for anything else, '' included."""
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def server_address(connection: Connection) -> str:
    """The IP address libpq connected to ('' for a socket or an unknown driver)."""
    raw: object = connection.connection.dbapi_connection  # SQLAlchemy's protocol hides psycopg's
    if not isinstance(raw, psycopg.Connection):
        return ""
    try:
        return raw.info.hostaddr
    except psycopg.NotSupportedError:
        return ""


def check_local_connection(connection: Connection) -> None:
    """Raise `ResetRefused` unless the connection is a loopback one to a non-Supabase server."""
    if not is_loopback(server_address(connection)):
        raise ResetRefused("not_local", NOT_LOCAL)
    if connection.execute(SUPABASE_PROBE).scalar_one():
        raise ResetRefused(
            "not_local",
            "the database is a Supabase project; a reset is for the local setup only",
        )


def lab_schema(connection: Connection) -> str:
    """The connection's schema; refuses a missing schema and the shared or system ones."""
    schema = connection.execute(text("SELECT current_schema()")).scalar_one_or_none()
    if schema is None:
        raise ResetRefused(
            "no_lab_schema", "the lab schema does not exist yet; run the migrations first"
        )
    name = str(schema)
    if name in FOREIGN_SCHEMAS or name.startswith("pg_"):
        raise ResetRefused(
            "no_lab_schema", "the connection is not on the lab's schema; nothing was changed"
        )
    return name


def _table_names(connection: Connection, schema: str) -> list[str]:
    rows = connection.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = :schema AND table_type = 'BASE TABLE' "
            "ORDER BY table_name"
        ),
        {"schema": schema},
    )
    return [str(row[0]) for row in rows]


def _split(names: list[str], *, keep_users: bool) -> tuple[list[str], list[str]]:
    kept_names = KEEP_ALWAYS | (KEEP_WITH_USERS if keep_users else frozenset())
    return (
        [name for name in names if name not in kept_names],
        [name for name in names if name in kept_names],
    )


def lab_tables(engine: Engine, *, keep_users: bool) -> tuple[list[str], list[str]]:
    """(tables to empty, tables to keep) among all tables of the connection's schema."""
    with engine.connect() as connection:
        return _split(_table_names(connection, lab_schema(connection)), keep_users=keep_users)


def reset_database(
    engine: Engine,
    store: ObjectStore,
    *,
    keep_users: bool = False,
    allow_remote: bool = False,
) -> ResetReport:
    """Empty the lab's tables and stored objects; see the module description."""
    if not allow_remote:
        check_local_target(engine, store)
    preparer = engine.dialect.identifier_preparer
    # One transaction: the checks, the table list and the TRUNCATE see the same
    # connection, and a failure anywhere leaves every row in place.
    with engine.begin() as connection:
        if not allow_remote:
            check_local_connection(connection)
        connection.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
        schema = lab_schema(connection)
        cleared, kept = _split(_table_names(connection, schema), keep_users=keep_users)
        if cleared:
            qualified = ", ".join(
                f"{preparer.quote_schema(schema)}.{preparer.quote(name)}" for name in cleared
            )
            # No CASCADE: a table that refers to an emptied one but is not listed
            # would make this fail instead of silently removing the accounts.
            connection.execute(text(f"TRUNCATE {qualified} RESTART IDENTITY"))

    object_keys = [entry.key for entry in store.list_objects()]
    if object_keys:
        store.delete(object_keys)
    ledger_keys: list[str] = []
    if not keep_users:
        ledger_keys = [entry.key for entry in store.list_ledger()]
        if ledger_keys:
            store.delete(ledger_keys)

    if isinstance(store, LocalObjectStore) and store.root.is_dir():
        for child in store.root.iterdir():
            if child.is_dir() and child.name.isdigit():
                with contextlib.suppress(OSError):
                    child.rmdir()
        if not keep_users:
            with contextlib.suppress(OSError):
                (store.root / LEDGER_PREFIX).rmdir()

    report = ResetReport(
        tables_cleared=len(cleared),
        tables_kept=len(kept),
        objects_removed=len(object_keys),
        ledger_entries_removed=len(ledger_keys),
        kept_users=keep_users,
    )
    logger.info(
        "database_reset",
        extra={
            "tables_cleared": report.tables_cleared,
            "objects_removed": report.objects_removed,
            "ledger_entries_removed": report.ledger_entries_removed,
            "kept_users": keep_users,
        },
    )
    return report

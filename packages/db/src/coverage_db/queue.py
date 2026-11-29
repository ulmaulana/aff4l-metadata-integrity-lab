"""The PostgreSQL job queue (Procrastinate 3.12) in the lab's schema (ADR 0006).

There is no resident worker. The api defers one `coverage.execute_run(run_id)`
job per queued run and processes the queue in short batches
(coverage_api.processing). Jobs of a run set go to that run set's own queue,
`run-set-<id>`; runs of a user's standalone mutations go to `user-<id>`. So a
run set page, or a user's runs page, can process only its own runs.

`batch_lock` lets one page-triggered batch run per run set or per user at a
time: a transaction-scoped advisory try-lock held for the batch's duration.

A run is deferred inside the same database transaction that marks it queued,
through Procrastinate's support for caller-provided connections, so a run is
never marked queued without its job (or the other way round). Procrastinate's
own connections (used by the batch processor) are short, carry the schema in
their startup options and never prepare statements, which keeps them usable
through Supabase's transaction pooler; the processor never LISTENs.
"""

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from enum import IntEnum
from typing import Any, Final, Protocol

import procrastinate
import psycopg
from sqlalchemy import Engine, text
from sqlmodel import Session

from coverage_db.engine import connection_options
from coverage_db.settings import DEFAULT_SCHEMA, libpq_url

EXECUTE_RUN: Final = "coverage.execute_run"
RUN_SET_QUEUE_PREFIX: Final = "run-set-"
USER_QUEUE_PREFIX: Final = "user-"


def queue_for(run_set_id: int | None, owner_id: int) -> str:
    """The queue of a run: its run set's own queue, else its owner's standalone queue."""
    if run_set_id is not None:
        return f"{RUN_SET_QUEUE_PREFIX}{run_set_id}"
    return f"{USER_QUEUE_PREFIX}{owner_id}"


def parse_queue(name: str) -> tuple[str, int] | None:
    """(`run_set` or `user`, id) for a queue name of the lab; None for any other name."""
    for prefix, kind in ((RUN_SET_QUEUE_PREFIX, "run_set"), (USER_QUEUE_PREFIX, "user")):
        number = name.removeprefix(prefix)
        if number != name and number.isdigit():
            return kind, int(number)
    return None


class BatchScope(IntEnum):
    """First key of the advisory lock of a page-triggered batch."""

    RUN_SET = 0x0C0F_0001
    USER = 0x0C0F_0002


@contextmanager
def batch_lock(engine: Engine, scope: BatchScope, ident: int) -> Iterator[bool]:
    """Try to hold the batch lock of one run set or user for the block; yields whether it did.

    The lock is transaction-scoped (`pg_try_advisory_xact_lock`), so it works
    through a transaction pooler; the transaction is kept open on its own
    connection while the block runs, and ends (releasing the lock) after it.
    """
    with engine.connect() as connection, connection.begin():
        acquired = bool(
            connection.execute(
                text("SELECT pg_try_advisory_xact_lock(:scope, :ident)"),
                {"scope": int(scope), "ident": int(ident)},
            ).scalar_one()
        )
        yield acquired


def create_connector(
    database_url: str, schema: str = DEFAULT_SCHEMA, *, max_connections: int = 3
) -> procrastinate.PsycopgConnector:
    """Procrastinate's connector with the lab's connection options and a small pool."""
    return procrastinate.PsycopgConnector(
        conninfo=libpq_url(database_url),
        kwargs=connection_options(schema),
        min_size=1,
        max_size=max_connections,
    )


def create_app(
    database_url: str, schema: str = DEFAULT_SCHEMA, *, max_connections: int = 3
) -> procrastinate.App:
    """A Procrastinate app on the lab's schema. Tasks are added by coverage_api.processing."""
    return procrastinate.App(
        connector=create_connector(database_url, schema, max_connections=max_connections)
    )


def dbapi_connection(session: Session) -> "psycopg.Connection[Any]":
    """The psycopg connection under the session's current transaction."""
    raw: object = session.connection().connection.dbapi_connection
    if not isinstance(raw, psycopg.Connection):
        raise TypeError("the session is not backed by a psycopg 3 connection")
    return raw


class RunDeferrer(Protocol):
    """Defers `coverage.execute_run` for one run inside the session's transaction."""

    def __call__(
        self, session: Session, run_id: int, *, queue: str, delay: dt.timedelta | None = None
    ) -> int: ...


class ProcrastinateDeferrer:
    """Defers runs through a Procrastinate app, on the session's own connection."""

    def __init__(self, app: procrastinate.App) -> None:
        self.app = app

    def __call__(
        self, session: Session, run_id: int, *, queue: str, delay: dt.timedelta | None = None
    ) -> int:
        options: dict[str, Any] = {"queue": queue, "connection": dbapi_connection(session)}
        if delay is not None:
            options["schedule_in"] = {"seconds": max(1, int(delay.total_seconds()))}
        return self.app.configure_task(EXECUTE_RUN, **options).defer(run_id=run_id)

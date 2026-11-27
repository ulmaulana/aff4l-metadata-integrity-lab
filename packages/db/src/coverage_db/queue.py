"""The PostgreSQL job queue (Procrastinate 3.12) in the lab's schema (ADR 0006).

There is no resident worker. The api defers one `coverage.execute_run(run_id)`
job per queued run and processes the queue in short batches
(coverage_api.processing). Jobs of a run set go to that run set's own queue,
`run-set-<id>`, so a run set page can process only its own runs; other runs
go to `runs`.

A run is deferred inside the same database transaction that marks it queued,
through Procrastinate's support for caller-provided connections, so a run is
never marked queued without its job (or the other way round). Procrastinate's
own connections (used by the batch processor) are short, carry the schema in
their startup options and never prepare statements, which keeps them usable
through Supabase's transaction pooler; the processor never LISTENs.
"""

import datetime as dt
from typing import Any, Final, Protocol

import procrastinate
import psycopg
from sqlmodel import Session

from coverage_db.engine import connection_options
from coverage_db.settings import DEFAULT_SCHEMA, libpq_url

EXECUTE_RUN: Final = "coverage.execute_run"
RUNS_QUEUE: Final = "runs"
RUN_SET_QUEUE_PREFIX: Final = "run-set-"


def queue_for(run_set_id: int | None) -> str:
    """The queue of a run: its run set's own queue, else the shared one."""
    return RUNS_QUEUE if run_set_id is None else f"{RUN_SET_QUEUE_PREFIX}{run_set_id}"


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

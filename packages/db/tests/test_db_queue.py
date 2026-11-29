"""Procrastinate's own connections use the lab's schema and its connection options."""

import asyncio
import selectors
import threading
from collections.abc import Coroutine
from typing import Any

import pytest
from sqlalchemy import Engine, text

from coverage_db.queue import (
    EXECUTE_RUN,
    BatchScope,
    batch_lock,
    create_app,
    parse_queue,
    queue_for,
)
from coverage_db.testing import TestDatabase, truncate_all

pytestmark = pytest.mark.postgres


def run_async[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """psycopg's async mode needs a selector event loop; Windows defaults to Proactor."""
    return asyncio.run(
        coroutine, loop_factory=lambda: asyncio.SelectorEventLoop(selectors.DefaultSelector())
    )


def jobs(engine: Engine) -> list[tuple[str, str, dict[str, int]]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT task_name, queue_name, args FROM procrastinate_jobs ORDER BY id")
        ).all()
    return [(row.task_name, row.queue_name, row.args) for row in rows]


def test_queue_names() -> None:
    assert queue_for(None, 4) == "user-4"  # standalone runs: one queue per owner
    assert queue_for(12, 4) == "run-set-12"
    assert parse_queue("run-set-12") == ("run_set", 12)
    assert parse_queue("user-4") == ("user", 4)
    for other in ("runs", "user-", "run-set-x", "user-4-1"):
        assert parse_queue(other) is None


def test_one_page_batch_per_run_set_or_user_at_a_time(engine: Engine) -> None:
    inside = threading.Event()
    release = threading.Event()
    seen: list[bool] = []

    def hold() -> None:
        with batch_lock(engine, BatchScope.RUN_SET, 5) as acquired:
            seen.append(acquired)
            inside.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert inside.wait(10)
    with batch_lock(engine, BatchScope.RUN_SET, 5) as second:
        assert second is False  # the same run set is busy
    with batch_lock(engine, BatchScope.RUN_SET, 6) as other_run_set:
        assert other_run_set is True
    with batch_lock(engine, BatchScope.USER, 5) as same_id_other_scope:
        assert same_id_other_scope is True
    release.set()
    holder.join(10)
    assert seen == [True]
    with batch_lock(engine, BatchScope.RUN_SET, 5) as after:
        assert after is True  # released when the holder's transaction ended


def test_async_pool_finds_the_queue_in_the_lab_schema(
    test_database: TestDatabase, engine: Engine
) -> None:
    truncate_all(engine)
    app = create_app(test_database.url, test_database.schema)

    async def defer() -> int:
        async with app.open_async():
            return await app.configure_task(EXECUTE_RUN, queue="user-1").defer_async(run_id=7)

    assert run_async(defer()) > 0
    assert jobs(engine) == [(EXECUTE_RUN, "user-1", {"run_id": 7})]


def test_sync_connector_finds_the_queue_in_the_lab_schema(
    test_database: TestDatabase, engine: Engine
) -> None:
    truncate_all(engine)
    app = create_app(test_database.url, test_database.schema)
    with app.open():
        app.configure_task(EXECUTE_RUN, queue=queue_for(3, 1)).defer(run_id=8)
    assert jobs(engine) == [(EXECUTE_RUN, "run-set-3", {"run_id": 8})]


def test_engine_connections_use_the_schema_without_session_state(engine: Engine) -> None:
    with engine.connect() as connection:
        search_path = connection.execute(text("SHOW search_path")).scalar_one()
    assert search_path.startswith("coverage_test_")

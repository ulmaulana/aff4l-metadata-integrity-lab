"""Tests for `python -m coverage_api.manage` commands."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import Engine

from coverage_api import manage
from coverage_api.context import ApiContext
from coverage_api.testing import Browser
from coverage_db import maintenance
from coverage_db.storage import FileKind, LocalObjectStore, ledger_key, new_key


def test_manage_parser_accepts_every_documented_command() -> None:
    parser = manage._parser()
    assert parser.parse_args(["process-loop"]).command == "process-loop"
    assert parser.parse_args(["process-loop", "--once", "--budget", "5"]).once is True
    assert parser.parse_args(["seed-demo"]).rebuild is False
    assert parser.parse_args(["seed-demo", "--rebuild"]).rebuild is True
    assert parser.parse_args(["maintenance"]).command == "maintenance"
    assert parser.parse_args(["purge-deleted-accounts"]).command == "purge-deleted-accounts"
    reset_args = parser.parse_args(["reset-db", "--yes", "--keep-users", "--seed-demo"])
    assert reset_args.command == "reset-db"
    assert reset_args.yes is True
    assert reset_args.keep_users is True
    assert reset_args.seed_demo is True


def test_reset_db_cli_requires_yes_confirmation(capsys: pytest.CaptureFixture[str]) -> None:
    assert manage.main(["reset-db"]) == 2
    assert "--yes" in capsys.readouterr().err


def test_reset_database_truncates_expected_tables_and_cleans_local_storage(
    tmp_path: Path,
) -> None:
    executed: list[str] = []

    class FakeConnection:
        def execute(self, statement: Any) -> None:
            executed.append(str(statement))

    class FakeEngine:
        @contextmanager
        def begin(self) -> Iterator[FakeConnection]:
            yield FakeConnection()

    store = LocalObjectStore(tmp_path / "storage")
    store.ensure_root()
    container_key = new_key(1, FileKind.CONTAINER)
    entry_key = ledger_key("a" * 64)
    store.put(container_key, b"container", "application/zip")
    store.put(entry_key, b"{}", "application/json")

    keep_report = maintenance.reset_database(cast(Engine, FakeEngine()), store, keep_users=True)
    assert keep_report.kept_users is True
    assert keep_report.tables_cleared == len(maintenance.LAB_DATA_TABLES) + len(
        maintenance.QUEUE_TABLES
    )
    assert keep_report.objects_removed == 1
    assert keep_report.ledger_entries_removed == 0
    assert '"user"' not in executed[0]
    assert "alembic_version" not in executed[0]
    assert "RESTART IDENTITY CASCADE" in executed[0]
    assert list(store.list_objects()) == []
    assert len(list(store.list_ledger())) == 1

    store.put(new_key(2, FileKind.ATTACHMENT), b"log", "text/plain")
    full_report = maintenance.reset_database(cast(Engine, FakeEngine()), store)
    assert full_report.kept_users is False
    assert full_report.tables_cleared == len(maintenance.APPLICATION_TABLES) + len(
        maintenance.QUEUE_TABLES
    )
    assert full_report.objects_removed == 1
    assert full_report.ledger_entries_removed == 1
    assert '"user"' in executed[1]
    assert "procrastinate_jobs" in executed[1]
    assert "alembic_version" not in executed[1]
    assert list(store.list_objects()) == []
    assert list(store.list_ledger()) == []
    assert list(store.root.iterdir()) == []


@pytest.mark.postgres
def test_seed_demo_is_idempotent_and_populates_the_public_matrix(
    context: ApiContext, anonymous: Browser
) -> None:
    first_id, created = manage.seed_demo(context)
    assert created is True
    second_id, created_again = manage.seed_demo(context)
    assert created_again is False
    assert second_id == first_id
    demo = anonymous.get("/api/demo").json()
    assert demo["run_set"]["id"] == first_id
    matrix = anonymous.get("/api/demo/matrix").json()
    ref = next(item for item in matrix["column_summaries"] if item["verifier"] == "reference")
    assert ref["baseline_verdict"] == "valid"
    assert ref["counts"] is True
    assert ref["supported"] == 11


@pytest.mark.postgres
def test_maintenance_and_purge_deleted_accounts_commands(
    context: ApiContext, alice: Browser
) -> None:
    assert alice.delete("/api/account").status_code == 200
    removed = manage.purge_deleted_accounts_command(context)
    assert removed == 1
    report = manage.run_maintenance_command(context)
    assert report.deleted_accounts == 0


@pytest.mark.postgres
def test_reset_db_command_empties_state_and_optionally_reseeds(
    context: ApiContext, anonymous: Browser
) -> None:
    manage.seed_demo(context)
    assert anonymous.get("/api/demo").status_code == 200

    report, demo_id = manage.reset_db_command(context)
    assert demo_id is None
    assert report.objects_removed > 0
    assert report.kept_users is False
    empty_response = anonymous.get("/api/demo")
    assert empty_response.status_code == 404
    assert empty_response.json()["error"]["code"] == "demo_unavailable"

    reseeded_report, reseeded_id = manage.reset_db_command(context, seed_demo_after=True)
    assert reseeded_report.kept_users is False
    assert reseeded_id is not None
    assert anonymous.get("/api/demo").status_code == 200

"""Batch processing of queued runs (ADR 0006), the internal endpoints and manage commands."""

import dataclasses
import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, col, select

import coverage_api.processing as processing
from coverage_api import manage
from coverage_api.app import create_app
from coverage_api.context import ApiContext
from coverage_api.processing import RunProcessor, process_batch
from coverage_api.testing import INTERNAL_SECRET, ORIGIN, Browser
from coverage_db.enums import RunStatus
from coverage_db.models import Container, Mutation, PendingUpload, Run, User
from coverage_db.queue import BatchScope, batch_lock
from coverage_db.runs import MAX_EXECUTING, claim_run
from coverage_db.storage import LocalObjectStore, StorageError

pytestmark = pytest.mark.postgres

INTERNAL = {"X-Coverage-Internal-Secret": INTERNAL_SECRET}


def run_set(browser: Browser, container_id: int, mutations: list[str]) -> dict[str, Any]:
    response = browser.post(
        "/api/run-sets",
        json={
            "name": "Batch",
            "sources": [{"signature_form": "cms", "container_id": container_id}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": mutations,
            "verifiers": ["reference"],
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def processor(context: ApiContext, **overrides: Any) -> RunProcessor:
    return RunProcessor(
        engine=context.engine,
        store=context.store,
        deferrer=context.deferrer,
        adapters=context.adapters(),
        clock=context.clock,
        **overrides,
    )


def statuses(db: Session, run_set_id: int) -> dict[RunStatus, int]:
    db.rollback()
    rows = db.exec(select(Run.status).where(col(Run.run_set_id) == run_set_id)).all()
    counts: dict[RunStatus, int] = {}
    for status in rows:
        counts[RunStatus(status)] = counts.get(RunStatus(status), 0) + 1
    return counts


def test_the_internal_endpoint_processes_every_accounts_queue(
    alice: Browser, bob: Browser, anonymous: Browser, cms_bytes: bytes, db: Session
) -> None:
    first = run_set(alice, alice.upload(cms_bytes)["id"], ["M1", "M12"])
    second = run_set(bob, bob.upload(cms_bytes)["id"], ["M5"])
    response = anonymous.client.post("/api/internal/process", headers=INTERNAL)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["executed"] == 3
    assert report["queued_remaining"] == 0
    assert report["stopped_by_budget"] is False
    assert statuses(db, first["id"]) == {RunStatus.FINISHED: 2}
    assert statuses(db, second["id"]) == {RunStatus.FINISHED: 1}
    remaining = db.connection().execute(text("SELECT count(*) FROM procrastinate_jobs")).scalar()
    assert remaining == 0  # successful jobs are deleted


def test_internal_endpoints_are_disabled_without_a_secret(context: ApiContext) -> None:
    settings = context.settings.model_copy(update={"internal_secret": None})
    app = create_app(dataclasses.replace(context, settings=settings))
    with TestClient(app, base_url=ORIGIN) as client:
        for path in ("/api/internal/process", "/api/internal/maintenance"):
            response = client.post(path, headers=INTERNAL)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "not_found"


def test_no_more_than_five_runs_execute_at_once(
    alice: Browser, cms_bytes: bytes, context: ApiContext, db: Session
) -> None:
    source = alice.upload(cms_bytes)["id"]
    busy = run_set(alice, source, ["M1", "M2", "M3", "M4", "M5"])
    waiting = run_set(alice, source, ["M12"])
    now = context.now()
    for run in db.exec(select(Run).where(col(Run.run_set_id) == busy["id"])).all():
        assert claim_run(db, run.id, now).run is not None  # five runs of other batches
        db.commit()
    assert statuses(db, busy["id"]) == {RunStatus.RUNNING: MAX_EXECUTING}
    report = process_batch(
        processor(context),
        context.queue_app_factory(),
        budget_seconds=30,
        queues=[f"run-set-{waiting['id']}"],
    )
    assert report.executed == 0
    assert report.deferred_busy == 1
    assert report.queued_remaining == 1
    assert statuses(db, waiting["id"]) == {RunStatus.QUEUED: 1}
    deferred = (
        db.connection()
        .execute(
            text(
                "SELECT status, scheduled_at > now() AS later FROM procrastinate_jobs "
                "WHERE queue_name = :queue"
            ),
            {"queue": f"run-set-{waiting['id']}"},
        )
        .one()
    )
    assert (deferred.status, deferred.later) == ("todo", True)


def test_a_batch_stops_when_its_budget_is_used(
    alice: Browser,
    cms_bytes: bytes,
    context: ApiContext,
    db: Session,
    capsys: pytest.CaptureFixture[str],
) -> None:
    created = run_set(alice, alice.upload(cms_bytes)["id"], [f"M{n}" for n in range(1, 13)])
    report = process_batch(processor(context), context.queue_app_factory(), budget_seconds=0.05)
    assert report.stopped_by_budget is True
    assert report.executed < 12
    assert report.executed + report.queued_remaining == 12
    counts = statuses(db, created["id"])
    assert counts.get(RunStatus.RUNNING, 0) == 0  # stopped gracefully: no run left half-done
    assert manage_once(context, capsys)["executed"] == report.queued_remaining


def manage_once(context: ApiContext, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    capsys.readouterr()
    arguments = manage._parser().parse_args(["process-loop", "--once"])
    assert manage.run(arguments, context) == 0
    (line,) = capsys.readouterr().out.splitlines()
    payload: dict[str, Any] = json.loads(line)
    return payload


def test_a_cut_off_run_is_retried_once_then_recorded_as_error(
    alice: Browser, cms_bytes: bytes, context: ApiContext, db: Session
) -> None:
    created = run_set(alice, alice.upload(cms_bytes)["id"], ["M1"])
    (run,) = db.exec(select(Run).where(col(Run.run_set_id) == created["id"])).all()
    long_ago = context.now() - dt.timedelta(minutes=30)
    assert claim_run(db, run.id, long_ago).run is not None  # a batch that was cut off
    db.commit()
    first = process_batch(processor(context), context.queue_app_factory(), budget_seconds=30)
    assert (first.recovered, first.failed_after_cut_off, first.executed) == (1, 0, 1)
    db.expire_all()
    finished = db.get(Run, run.id)
    assert finished is not None
    assert finished.status is RunStatus.FINISHED
    assert finished.attempts == 2
    assert finished.manifest is not None
    assert finished.manifest["result"] == "detected"

    again = run_set(alice, created["plan"]["sources"][0]["container_id"], ["M5"])
    (second,) = db.exec(select(Run).where(col(Run.run_set_id) == again["id"])).all()
    assert claim_run(db, second.id, long_ago).run is not None
    db.commit()
    db.connection().execute(  # as if this were already its second attempt
        text("UPDATE run SET attempts = 2 WHERE id = :id"), {"id": second.id}
    )
    db.commit()
    report = process_batch(processor(context), context.queue_app_factory(), budget_seconds=30)
    assert report.failed_after_cut_off == 1
    db.expire_all()
    failed = db.get(Run, second.id)
    assert failed is not None
    assert failed.status is RunStatus.FINISHED
    assert failed.manifest is not None
    assert failed.manifest["result"] == "error"
    assert "cut off" in str(failed.manifest["error"])


def test_a_missing_mutated_container_is_recorded_as_error(
    alice: Browser, cms_bytes: bytes, context: ApiContext, db: Session, store: LocalObjectStore
) -> None:
    created = run_set(alice, alice.upload(cms_bytes)["id"], ["M1"])
    (run,) = db.exec(select(Run).where(col(Run.run_set_id) == created["id"])).all()
    mutation = db.get(Mutation, run.mutation_id)
    assert mutation is not None
    mutated = db.get(Container, mutation.mutated_container_id)
    assert mutated is not None
    store.delete([mutated.storage_path])
    assert alice.post(f"/api/run-sets/{created['id']}/process").json()["batch"]["executed"] == 1
    detail = alice.get(f"/api/runs/{run.id}").json()
    assert detail["result"] == "error"
    assert "reading the mutated container failed" in detail["manifest"]["error"]


def test_internal_maintenance_reports_each_step(
    alice: Browser, anonymous: Browser, context: ApiContext, db: Session, clock: Any
) -> None:
    alice.post("/api/containers/uploads", json={"file_name": "x.zip", "size": 10})
    clock.offset = dt.timedelta(hours=1)
    response = anonymous.client.post("/api/internal/maintenance", headers=INTERNAL)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["expired_uploads"] == 1
    assert set(report) == {
        "expired_containers",
        "deleted_accounts",
        "expired_sessions",
        "expired_uploads",
        "orphan_objects",
    }
    db.rollback()
    assert db.exec(select(PendingUpload)).all() == []


def test_manage_commands_print_one_json_object(
    alice: Browser,
    admin_browser: Browser,
    context: ApiContext,
    db: Session,
    capsys: pytest.CaptureFixture[str],
) -> None:
    alice_id = db.exec(select(User).where(User.username == "alice")).one().id
    assert admin_browser.delete(f"/api/admin/users/{alice_id}").status_code == 200
    for argv in (["purge-deleted-accounts"], ["maintenance"], ["process-loop", "--once"]):
        assert manage.run(manage._parser().parse_args(argv), context) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [line["command"] for line in lines] == [
        "purge-deleted-accounts",
        "maintenance",
        "process-loop",
    ]
    assert lines[0]["removed"] == 1
    assert lines[2]["executed"] == 0
    db.rollback()
    assert db.get(User, alice_id) is None


def test_manage_main_reads_its_settings_from_the_environment(
    context: ApiContext,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    settings = context.settings
    assert settings.storage_dir is not None
    monkeypatch.chdir(tmp_path)  # never a developer's .env with real storage or database
    monkeypatch.setenv("COVERAGE_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("COVERAGE_DATABASE_SCHEMA", settings.database_schema)
    monkeypatch.setenv("COVERAGE_PUBLIC_URL", ORIGIN)
    monkeypatch.setenv("COVERAGE_STORAGE_DIR", str(settings.storage_dir))
    assert manage.main(["maintenance"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    results = [line for line in lines if "command" in line]  # the rest are JSON log events
    assert [line["command"] for line in results] == ["maintenance"]
    with pytest.raises(SystemExit):
        manage.main(["no-such-command"])


def test_a_job_that_fails_before_the_claim_is_picked_up_by_a_later_batch(
    alice: Browser,
    cms_bytes: bytes,
    context: ApiContext,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's proof: a transient error in the claim used to leave the run queued forever."""
    source = alice.upload(cms_bytes)
    created = alice.post(
        "/api/mutations",
        json={
            "source_container_id": source["id"],
            "mutation": "M12",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference"],
        },
    ).json()
    run_id = created["runs"][0]["id"]
    real_claim = claim_run
    calls = {"n": 0}

    def flaky_claim(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:  # e.g. the pooler dropped the connection
            raise OperationalError("SELECT pg_advisory_xact_lock", {}, Exception("reset"))
        return real_claim(*args, **kwargs)

    monkeypatch.setattr(processing, "claim_run", flaky_claim)
    first = processing.run_batch(context, budget_seconds=5)
    assert first.executed == 0
    later = processing.run_batch(context, budget_seconds=5)
    assert later.recovered == 1
    assert later.executed == 1
    db.expire_all()
    run = db.get(Run, run_id)
    assert run is not None
    assert run.status is RunStatus.FINISHED
    assert run.baseline_verdict is not None
    assert alice.get("/api/account").json()["usage"]["queued_jobs"] == 0


def test_one_page_batch_per_run_set_and_per_user(
    alice: Browser, cms_bytes: bytes, context: ApiContext, db: Session
) -> None:
    source = alice.upload(cms_bytes)["id"]
    created = run_set(alice, source, ["M12"])
    owner = db.exec(select(User).where(User.username == "alice")).one().id
    with batch_lock(context.engine, BatchScope.RUN_SET, created["id"]) as held:
        assert held
        busy = alice.post(f"/api/run-sets/{created['id']}/process")
        assert busy.status_code == 202
        assert busy.json()["busy"] is True
        assert busy.json()["batch"]["executed"] == 0
        assert busy.json()["run_set"]["status_counts"] == {"queued": 1}
    with batch_lock(context.engine, BatchScope.USER, owner) as held:
        assert held
        user_busy = alice.post("/api/runs/process")
        assert user_busy.status_code == 202
        assert user_busy.json() == {
            "busy": True,
            "batch": user_busy.json()["batch"],
        }
        assert user_busy.json()["batch"]["executed"] == 0
    done = alice.post(f"/api/run-sets/{created['id']}/process")
    assert done.status_code == 200
    assert done.json()["busy"] is False
    assert done.json()["batch"]["executed"] == 1


def test_a_storage_failure_records_the_run_as_error(
    alice: Browser, cms_bytes: bytes, context: ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = run_set(alice, alice.upload(cms_bytes)["id"], ["M1"])

    def unavailable(key: str, max_bytes: int) -> bytes:
        raise StorageError("reading an object: ConnectError")

    monkeypatch.setattr(context.store, "get", unavailable)
    report = alice.post(f"/api/run-sets/{created['id']}/process").json()["batch"]
    assert report["executed"] == 1
    (run,) = alice.get("/api/runs", params={"run_set_id": created["id"]}).json()["items"]
    detail = alice.get(f"/api/runs/{run['id']}").json()
    assert (detail["status"], detail["result"]) == ("finished", "error")
    assert "ConnectError" in detail["manifest"]["error"]

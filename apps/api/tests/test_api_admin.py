import json
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from coverage_api.testing import ADMIN_USERNAME, INTERNAL_SECRET, Browser
from coverage_core.openssl import openssl_version
from coverage_db.erasure import account_hash, ledger_hmac_key
from coverage_db.models import User
from coverage_db.storage import LocalObjectStore

pytestmark = pytest.mark.postgres


def user_id(db: Session, username: str) -> int:
    return db.exec(select(User).where(User.username == username)).one().id


def test_queue_status_counts_jobs_and_lists_failures(
    admin_browser: Browser, alice: Browser, cms_bytes: bytes, db: Session
) -> None:
    source = alice.upload(cms_bytes)
    runs = [
        alice.post(
            "/api/mutations",
            json={
                "source_container_id": source["id"],
                "mutation": mutation,
                "hash_algorithm": "sha256",
                "signature_form": "cms",
                "verifiers": ["reference"],
            },
        ).json()["runs"][0]
        for mutation in ("M1", "M5")
    ]
    db.connection().execute(
        text("UPDATE procrastinate_jobs SET status = 'failed' WHERE args->>'run_id' = :run"),
        {"run": str(runs[0]["id"])},
    )
    db.commit()
    status = admin_browser.get("/api/admin/queue").json()
    counts = {(item["queue"], item["status"]): item["count"] for item in status["jobs"]}
    queue = f"user-{user_id(db, 'alice')}"  # standalone runs: the owner's own queue
    assert counts == {(queue, "failed"): 1, (queue, "todo"): 1}
    assert status["failures"][0]["run_id"] == runs[0]["id"]
    assert status["run_statuses"] == {"queued": 2}
    assert status["live_workers"] == 0


def test_verifier_health_lists_adapters_capability_tables_and_openssl(
    admin_browser: Browser,
) -> None:
    health = admin_browser.get("/api/admin/verifiers").json()
    adapters = {item["key"]: item for item in health["adapters"]}
    assert set(adapters) == {
        "reference",
        "aff4-forensic",
        "factum-rs",
        "gemino",
        "factum-rs-library",
        "gemino-library",
    }
    assert adapters["reference"]["capability_confirmed"] is True
    assert adapters["reference"]["runs_in_service"] is True
    assert adapters["aff4-forensic"]["runs_in_service"] is False  # imported from CI
    for library_path in ("factum-rs-library", "gemino-library"):  # imported from CI (ADR 0010)
        assert adapters[library_path]["mode"] == "automated"
        assert adapters[library_path]["runs_in_service"] is False
    assert adapters["gemino"]["mode"] == "manual"
    assert adapters["gemino"]["runs_in_service"] is False
    assert health["openssl"]["available"] is True
    assert health["openssl"]["version"].startswith("OpenSSL ")
    tables = {item["verifier"]: item for item in health["capability_tables"]}
    assert tables["reference"]["has_adapter"] is True
    assert "primary_hash.sha256" in tables["reference"]["protections"]


def test_user_list_shows_quota_use(
    admin_browser: Browser, alice: Browser, cms_bytes: bytes
) -> None:
    alice.upload(cms_bytes)
    page = admin_browser.get("/api/admin/users").json()
    assert page["total"] == 2
    rows = {item["user"]["username"]: item for item in page["items"]}
    assert rows["alice"]["usage"]["storage_bytes"] == len(cms_bytes)
    assert rows["alice"]["user"]["display_name"] == "Alice Fixture"
    assert rows[ADMIN_USERNAME]["user"]["is_admin"] is True
    assert rows["alice"]["user"]["is_admin"] is False
    assert rows["alice"]["deletion_pending"] is False
    assert rows["alice"]["password_set"] is True
    for item in page["items"]:
        assert set(item["user"]) == {
            "id",
            "username",
            "display_name",
            "is_admin",
            "suspended",
            "created_at",
        }
    assert "password" not in json.dumps(page).replace("password_set", "")
    assert all(item["usage"]["storage_bytes_limit"] == 200 * 1024 * 1024 for item in page["items"])


def test_suspend_unsuspend_and_delete_an_account(
    admin_browser: Browser, alice: Browser, db: Session
) -> None:
    alice_id = user_id(db, "alice")
    suspended = admin_browser.post(f"/api/admin/users/{alice_id}/suspend").json()
    assert suspended["suspended"] is True
    assert alice.get("/api/containers").status_code == 403
    admin_browser.post(f"/api/admin/users/{alice_id}/unsuspend")
    assert alice.get("/api/containers").status_code == 200
    deleted = admin_browser.delete(f"/api/admin/users/{alice_id}")
    assert deleted.json()["scheduled"] is True
    assert alice.get("/api/me").json()["signed_in"] is False
    assert admin_browser.delete(f"/api/admin/users/{alice_id}").status_code == 404
    actions = [event["action"] for event in admin_browser.get("/api/admin/audit").json()["items"]]
    assert {"admin_suspend", "admin_unsuspend", "admin_delete"} <= set(actions)


def test_admin_accounts_and_unknown_accounts_cannot_be_changed(
    admin_browser: Browser, db: Session
) -> None:
    admin_id = user_id(db, ADMIN_USERNAME)
    response = admin_browser.post(f"/api/admin/users/{admin_id}/suspend")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "admin_account"
    assert admin_browser.post("/api/admin/users/987654/suspend").status_code == 404


def test_audit_log_pages_and_filters(
    admin_browser: Browser, browser_factory: Callable[[], Browser]
) -> None:
    for username in ("carol", "dave", "erin"):
        assert browser_factory().register(username).status_code == 201
        assert browser_factory().sign_in(username).status_code == 200
    first = admin_browser.get("/api/admin/audit", params={"action": "sign_in", "limit": 2}).json()
    assert first["total"] == 3
    assert len(first["items"]) == 2
    second = admin_browser.get(
        "/api/admin/audit", params={"action": "sign_in", "limit": 2, "offset": 2}
    ).json()
    assert {item["id"] for item in first["items"]}.isdisjoint(
        {item["id"] for item in second["items"]}
    )
    for item in first["items"] + second["items"]:
        assert item["actor_username"] in {"carol", "dave", "erin"}
        assert item["details"] == {}
    registered = admin_browser.get("/api/admin/audit", params={"action": "register"}).json()
    assert {item["actor_username"] for item in registered["items"]} == {
        ADMIN_USERNAME,
        "carol",
        "dave",
        "erin",
    }


def test_verifier_health_reports_a_missing_openssl(
    admin_browser: Browser, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("COVERAGE_OPENSSL", str(tmp_path / "no-openssl.exe"))
    openssl_version.cache_clear()  # the version is cached per process
    try:
        openssl = admin_browser.get("/api/admin/verifiers").json()["openssl"]
    finally:
        openssl_version.cache_clear()
    assert openssl["available"] is False
    assert openssl["version"] is None
    assert "cannot run" in openssl["detail"]


@pytest.mark.parametrize("by_admin", [True, False])
def test_account_deletion_writes_an_erasure_ledger_entry_without_personal_data(
    by_admin: bool,
    admin_browser: Browser,
    alice: Browser,
    db: Session,
    store: LocalObjectStore,
) -> None:
    account = db.exec(select(User).where(User.username == "alice")).one()
    if by_admin:
        response = admin_browser.delete(f"/api/admin/users/{account.id}")
    else:
        response = alice.delete("/api/account")
    assert response.status_code == 200, response.text
    (entry,) = list(store.list_ledger())
    key = ledger_hmac_key(INTERNAL_SECRET)
    expected = account_hash(account.id, account.created_at, key)
    assert entry.key == f"erasure-ledger/{expected}.json"
    body = json.loads(store.get(entry.key, max_bytes=4096))
    assert set(body) == {"requested_at"}
    raw = store.get(entry.key, max_bytes=4096).decode("utf-8")
    assert "alice" not in raw.lower()
    assert "user:" not in raw

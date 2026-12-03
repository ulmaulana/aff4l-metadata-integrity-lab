from collections.abc import Callable

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from coverage_api.testing import ADMIN_SUBJECT, Browser, FakeProviders
from coverage_db.models import User

pytestmark = pytest.mark.postgres


def user_id(db: Session, subject: str) -> int:
    return db.exec(select(User).where(User.subject == subject)).one().id


def test_queue_status_counts_jobs_and_lists_failures(
    admin_browser: Browser, alice: Browser, cms_bytes: bytes, db: Session
) -> None:
    source = alice.upload(cms_bytes)
    first = alice.post(
        "/api/mutations",
        json={
            "source_container_id": source["id"],
            "mutation": "M1",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference"],
        },
    ).json()["runs"][0]
    alice.post(
        "/api/mutations",
        json={
            "source_container_id": source["id"],
            "mutation": "M2",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference"],
        },
    )
    db.connection().execute(
        text("UPDATE procrastinate_jobs SET status = 'failed' WHERE args->>'run_id' = :run"),
        {"run": str(first["id"])},
    )
    db.commit()
    status = admin_browser.get("/api/admin/queue").json()
    counts = {(item["queue"], item["status"]): item["count"] for item in status["jobs"]}
    assert counts == {("runs", "failed"): 1, ("runs", "todo"): 1}
    assert status["failures"][0]["run_id"] == first["id"]
    assert status["run_statuses"] == {"queued": 2}
    assert status["live_workers"] == 0


def test_verifier_health_lists_adapters_and_capability_tables(admin_browser: Browser) -> None:
    health = admin_browser.get("/api/admin/verifiers").json()
    assert "available" in health["openssl"]
    adapters = {item["key"]: item for item in health["adapters"]}
    assert adapters["reference"]["capability_confirmed"] is True
    assert adapters["reference"]["runs_in_service"] is True
    assert adapters["aff4-forensic"]["runs_in_service"] is False
    assert adapters["fixture-manual"]["mode"] == "manual"
    tables = {item["verifier"]: item for item in health["capability_tables"]}
    assert tables["reference"]["has_adapter"] is True
    assert "primary_hash.sha256" in tables["reference"]["protections"]


def test_user_list_shows_quota_use(
    admin_browser: Browser, alice: Browser, cms_bytes: bytes
) -> None:
    alice.upload(cms_bytes)
    page = admin_browser.get("/api/admin/users").json()
    assert page["total"] == 2
    rows = {item["user"]["display_name"]: item for item in page["items"]}
    assert rows["Alice Fixture"]["usage"]["storage_bytes"] == len(cms_bytes)
    assert rows["Admin Fixture"]["user"]["is_admin"] is True
    assert rows["Alice Fixture"]["deletion_pending"] is False
    assert all(item["usage"]["storage_bytes_limit"] == 200 * 1024 * 1024 for item in page["items"])


def test_suspend_unsuspend_and_delete_an_account(
    admin_browser: Browser, alice: Browser, db: Session
) -> None:
    alice_id = user_id(db, "1001")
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
    admin_id = user_id(db, ADMIN_SUBJECT)
    response = admin_browser.post(f"/api/admin/users/{admin_id}/suspend")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "admin_account"
    assert admin_browser.post("/api/admin/users/987654/suspend").status_code == 404


def test_audit_log_pages_and_filters(
    admin_browser: Browser,
    browser_factory: Callable[[], Browser],
    providers: FakeProviders,
) -> None:
    for subject in ("2001", "2002", "2003"):
        browser_factory().sign_in(providers, subject)
    first = admin_browser.get("/api/admin/audit", params={"action": "sign_in", "limit": 2}).json()
    assert first["total"] == 4
    assert len(first["items"]) == 2
    second = admin_browser.get(
        "/api/admin/audit", params={"action": "sign_in", "limit": 2, "offset": 2}
    ).json()
    assert {item["id"] for item in first["items"]}.isdisjoint(
        {item["id"] for item in second["items"]}
    )
    for item in first["items"] + second["items"]:
        assert "email" not in str(item["details"])

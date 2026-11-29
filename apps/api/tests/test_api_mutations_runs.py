import hashlib
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import text
from sqlmodel import Session

from coverage_api.testing import Browser
from coverage_db.storage import LocalObjectStore

pytestmark = pytest.mark.postgres

PNG = b"\x89PNG\r\n\x1a\n" + b"fixture screenshot bytes"


def create_mutation(
    browser: Browser, container_id: int, mutation: str, verifiers: list[str], **extra: Any
) -> dict[str, Any]:
    response = browser.post(
        "/api/mutations",
        json={
            "source_container_id": container_id,
            "mutation": mutation,
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": verifiers,
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def test_mutation_with_a_verifier_queues_a_run_that_the_worker_finishes(
    alice: Browser, cms_bytes: bytes, worker: Callable[[], int], db: Session
) -> None:
    source = alice.upload(cms_bytes)
    created = create_mutation(alice, source["id"], "M1", ["reference"])
    mutation = created["mutation"]
    assert mutation["changed_members"] == ["information.turtle"]
    assert mutation["title"] == "Edit a value in primary metadata"
    (run,) = created["runs"]
    assert run["status"] == "queued"
    assert run["requested_by_owner"] is True
    jobs = db.connection().execute(text("SELECT task_name, args FROM procrastinate_jobs")).all()
    assert [(job.task_name, job.args) for job in jobs] == [
        ("coverage.execute_run", {"run_id": run["id"]})
    ]
    assert worker() == 1
    detail = alice.get(f"/api/runs/{run['id']}").json()
    assert detail["status"] == "finished"
    assert detail["result"] == "detected"
    manifest = detail["manifest"]
    assert manifest["spec_revision"].startswith("AFF4-L Standard v1.0-ALPHA")
    assert manifest["source_digest"] == source["digest"]
    assert manifest["recipe"]["mutation"] == "M1"
    assert manifest["sandboxed"] is False
    assert manifest["manual"] is False


def test_diff_members_and_hash_impact_of_a_mutation(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    mutation = create_mutation(alice, source["id"], "M1", [])["mutation"]
    members = alice.get(f"/api/mutations/{mutation['id']}/members").json()["members"]
    changed = [member["name"] for member in members if member["status"] != "unchanged"]
    assert changed == ["information.turtle"]
    by_name = {member["name"]: member for member in members}
    assert by_name["information.turtle"]["role"] == "primary_metadata"
    assert by_name["information.turtle"]["turtle"] is True
    assert by_name["information.turtle.hashes"]["role"] == "hash_file"
    assert by_name["information.turtle.sig"]["role"] == "signature"
    assert by_name["information.turtle.sig"]["turtle"] is False
    turtle = {member["name"] for member in members if member["turtle"]}
    assert turtle <= {name for name in by_name if name.startswith("information.turtle")}
    diff = alice.get(
        f"/api/mutations/{mutation['id']}/diff", params={"member": "information.turtle"}
    ).json()
    assert {line["op"] for line in diff["lines"]} == {"equal", "removed", "added"}
    assert (
        alice.get(f"/api/mutations/{mutation['id']}/diff", params={"member": "nope"}).status_code
        == 404
    )
    impact = alice.get(f"/api/mutations/{mutation['id']}/hash-impact").json()
    assert all(item["match"] for item in impact["source"])
    primary = [item for item in impact["mutated"] if item["member"] == "information.turtle"]
    assert primary and not any(item["match"] for item in primary)
    sha256 = next(item for item in primary if item["algorithm"] == "sha256")
    assert len(sha256["recorded_bits"]) == 256
    assert sha256["differing_count"] == len(sha256["differing_bits"]) > 0


def test_removed_members_keep_their_role_from_the_source(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    mutation = create_mutation(alice, source["id"], "M6", [])["mutation"]
    members = alice.get(f"/api/mutations/{mutation['id']}/members").json()["members"]
    (removed,) = [member for member in members if member["status"] == "removed"]
    assert removed["name"] == "information.turtle.hashes"
    assert removed["role"] == "hash_file"
    assert removed["turtle"] is True


def test_value_edit_with_a_chosen_field_and_value(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    fields = alice.get(
        f"/api/containers/{source['id']}/fields", params={"member": "information.turtle"}
    ).json()["fields"]
    target = next(field for field in fields if field["kind"] == "string")
    mutation = create_mutation(
        alice, source["id"], "M1", [], field_index=target["index"], new_value="fixture edit"
    )["mutation"]
    assert mutation["recipe"]["params"]["new_value"] == "fixture edit"
    assert mutation["recipe"]["params"]["field_index"] == target["index"]
    same = alice.post(
        "/api/mutations",
        json={
            "source_container_id": source["id"],
            "mutation": "M1",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "field_index": target["index"],
            "new_value": target["value"],
        },
    )
    assert same.status_code == 422
    assert same.json()["error"]["code"] == "mutation_invalid"


def test_mutation_that_does_not_apply_is_refused(alice: Browser) -> None:
    built = alice.post("/api/containers/build", data={"signature": "none"}).json()
    response = alice.post(
        "/api/mutations",
        json={
            "source_container_id": built["id"],
            "mutation": "M7",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "mutation_not_applicable"


def test_unknown_verifier_is_refused(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    response = alice.post(
        "/api/mutations",
        json={
            "source_container_id": source["id"],
            "mutation": "M1",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["no-such-verifier"],
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_verifier"
    assert alice.get("/api/mutations").json()["total"] == 0


def start_evidence(
    browser: Browser, run_id: int, name: str, data: bytes, content_type: str
) -> dict[str, Any]:
    response = browser.post(
        f"/api/runs/{run_id}/evidence-uploads",
        json={"file_name": name, "size": len(data), "content_type": content_type},
    )
    assert response.status_code == 201, response.text
    ticket: dict[str, Any] = response.json()
    assert ticket["upload_url"].startswith("/api/storage/local/")
    assert ticket["max_bytes"] == 5 * 1024 * 1024
    assert browser.send_to_signed_url(ticket, data).status_code == 204
    return ticket


def test_manual_run_records_verdict_version_note_and_evidence(
    alice: Browser, cms_bytes: bytes, store: LocalObjectStore
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M5", ["factum-rs"])["runs"]
    assert run["status"] == "awaiting_manual"
    assert run["manual"] is True
    ticket = start_evidence(alice, run["id"], "screen.png", PNG, "image/png")
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result",
        json={
            "verdict": "valid",
            "tool_version": "2.6.0",
            "note": "Shown as valid.",
            "evidence_upload_id": ticket["upload_id"],
        },
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["status"] == "finished"
    assert detail["result"] == "missed"
    assert detail["manifest"]["manual"] is True
    assert detail["manifest"]["details"]["tool_version"] == "2.6.0"
    assert detail["manifest"]["details"]["evidence_sha256"] == hashlib.sha256(PNG).hexdigest()
    assert detail["attachment"]["content_type"] == "image/png"
    attachment = alice.get(f"/api/runs/{run['id']}/attachment").json()
    assert attachment["file_name"] == f"run-{run['id']}-evidence.png"
    assert alice.get(attachment["url"]).content == PNG
    again = alice.post(
        f"/api/runs/{run['id']}/manual-result", json={"verdict": "valid", "tool_version": "1"}
    )
    assert again.status_code == 409
    reused = alice.post(
        f"/api/runs/{run['id']}/evidence-uploads",
        json={"file_name": "x.png", "size": 10, "content_type": "image/png"},
    )
    assert reused.status_code == 409  # the run no longer waits for a result
    assert len([item for item in store.list_objects() if item.key.endswith(".bin")]) == 1


def test_manual_run_without_evidence_and_with_an_unsupported_protection(
    alice: Browser, cms_bytes: bytes
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M5", ["gemino"])["runs"]
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result",
        json={"verdict": "valid", "tool_version": "2.11.0"},
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["result"] == "not_supported"  # Gemino 2.11.0 checks no metadata hash
    assert detail["attachment"] is None
    assert alice.get(f"/api/runs/{run['id']}/attachment").status_code == 404


@pytest.mark.parametrize(
    ("name", "content", "media_type"),
    [
        ("shot.png", b"not really a png", "image/png"),
        ("shot.jpg", PNG, "image/jpeg"),
        ("log.txt", b"\xff\xfe\x00binary", "text/plain"),
    ],
)
def test_manual_evidence_content_must_match_png_jpeg_or_text(
    alice: Browser,
    cms_bytes: bytes,
    store: LocalObjectStore,
    name: str,
    content: bytes,
    media_type: str,
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M5", ["factum-rs"])["runs"]
    ticket = start_evidence(alice, run["id"], name, content, media_type)
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result",
        json={"verdict": "invalid", "tool_version": "1", "evidence_upload_id": ticket["upload_id"]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_evidence"
    assert alice.get(f"/api/runs/{run['id']}").json()["status"] == "awaiting_manual"
    assert [item for item in store.list_objects() if item.key.endswith(".bin")] == []


@pytest.mark.parametrize("media_type", ["image/gif", "text/html", "application/pdf"])
def test_evidence_uploads_accept_only_png_jpeg_or_text(
    alice: Browser, cms_bytes: bytes, media_type: str
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M5", ["factum-rs"])["runs"]
    response = alice.post(
        f"/api/runs/{run['id']}/evidence-uploads",
        json={"file_name": "x", "size": 10, "content_type": media_type},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_evidence_above_5_mb_is_refused(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M5", ["factum-rs"])["runs"]
    response = alice.post(
        f"/api/runs/{run['id']}/evidence-uploads",
        json={"file_name": "x.png", "size": 5 * 1024 * 1024 + 1, "content_type": "image/png"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "upload_too_large"


def test_evidence_upload_belongs_to_its_run(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    first, second = create_mutation(alice, source["id"], "M5", ["factum-rs", "gemino"])["runs"]
    ticket = start_evidence(alice, first["id"], "shot.png", PNG, "image/png")
    response = alice.post(
        f"/api/runs/{second['id']}/manual-result",
        json={"verdict": "valid", "tool_version": "1", "evidence_upload_id": ticket["upload_id"]},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    unsent = alice.post(
        f"/api/runs/{first['id']}/evidence-uploads",
        json={"file_name": "shot.png", "size": len(PNG), "content_type": "image/png"},
    ).json()
    early = alice.post(
        f"/api/runs/{first['id']}/manual-result",
        json={"verdict": "valid", "tool_version": "1", "evidence_upload_id": unsent["upload_id"]},
    )
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "upload_missing"
    assert alice.get(f"/api/runs/{first['id']}").json()["status"] == "awaiting_manual"


def test_manual_result_cannot_be_recorded_for_an_automated_run(
    alice: Browser, cms_bytes: bytes
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M1", ["reference"])["runs"]
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result", json={"verdict": "valid", "tool_version": "1"}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "run_state"


def test_rerun_and_run_filters(alice: Browser, cms_bytes: bytes, worker: Callable[[], int]) -> None:
    source = alice.upload(cms_bytes)
    first = create_mutation(alice, source["id"], "M1", ["reference"])["runs"][0]
    create_mutation(alice, source["id"], "M7", ["reference"])
    worker()
    again = alice.post(f"/api/runs/{first['id']}/rerun")
    assert again.status_code == 201
    assert again.json()["rerun_of_id"] == first["id"]
    worker()
    runs = alice.get("/api/runs").json()
    assert runs["total"] == 3
    assert runs["items"][0]["id"] == again.json()["id"]
    detected = alice.get("/api/runs", params={"result": "detected"}).json()
    assert {item["catalog_id"] for item in detected["items"]} == {"M1"}
    missed = alice.get("/api/runs", params={"result": "missed", "mutation": "M7"}).json()
    assert missed["total"] == 1
    by_verifier = alice.get("/api/runs", params={"verifier": "reference", "limit": 1}).json()
    assert by_verifier["total"] == 3
    assert len(by_verifier["items"]) == 1


def test_daily_run_quota(alice: Browser, cms_bytes: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    from coverage_api.context import ApiContext
    from coverage_db.quotas import QuotaLimits

    context: ApiContext = alice.client.app.state.context  # type: ignore[attr-defined]
    monkeypatch.setattr(context, "quotas", QuotaLimits(runs_per_day=1))
    source = alice.upload(cms_bytes)
    create_mutation(alice, source["id"], "M1", ["reference"])
    response = alice.post(
        "/api/mutations",
        json={
            "source_container_id": source["id"],
            "mutation": "M2",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference"],
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["details"]["kind"] == "runs_per_day"
    assert alice.get("/api/mutations").json()["total"] == 1  # the refused mutation rolled back


def test_mutation_added_to_a_run_set_must_use_its_source(
    alice: Browser, cms_bytes: bytes, raw_bytes: bytes
) -> None:
    cms = alice.upload(cms_bytes)
    other = alice.upload(cms_bytes)
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "One source",
            "sources": [{"signature_form": "cms", "container_id": cms["id"]}],
            "mutations": ["M12"],
            "verifiers": ["reference"],
        },
    ).json()
    refused = alice.post(
        "/api/mutations",
        json={
            "source_container_id": other["id"],
            "mutation": "M1",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference"],
            "run_set_id": run_set["id"],
        },
    )
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "run_set_source_mismatch"
    added = create_mutation(alice, cms["id"], "M1", ["reference"], run_set_id=run_set["id"])
    assert added["runs"][0]["run_set_id"] == run_set["id"]


def test_run_lists_carry_sandboxed_imported_manual_and_filter_by_baseline(
    alice: Browser, cms_bytes: bytes, worker: Callable[[], int]
) -> None:
    source = alice.upload(cms_bytes)
    (baseline,) = create_mutation(alice, source["id"], "M12", ["reference"])["runs"]
    (manual,) = create_mutation(alice, source["id"], "M5", ["gemino"])["runs"]
    assert baseline["sandboxed"] is None  # no manifest yet
    worker()
    items = {item["id"]: item for item in alice.get("/api/runs").json()["items"]}
    assert items[baseline["id"]]["sandboxed"] is False  # in-process in the service
    assert (items[baseline["id"]]["imported"], items[baseline["id"]]["manual"]) == (False, False)
    assert items[manual["id"]]["manual"] is True
    assert items[manual["id"]]["sandboxed"] is None
    valid = alice.get("/api/runs", params={"baseline_verdict": "valid"}).json()
    assert [item["id"] for item in valid["items"]] == [baseline["id"]]
    assert alice.get("/api/runs", params={"baseline_verdict": "invalid"}).json()["total"] == 0


def test_a_user_processes_only_their_own_standalone_runs(
    alice: Browser, bob: Browser, cms_bytes: bytes, worker: Callable[[], int]
) -> None:
    mine = alice.upload(cms_bytes)
    theirs = bob.upload(cms_bytes)
    (alice_run,) = create_mutation(alice, mine["id"], "M1", ["reference"])["runs"]
    (bob_run,) = create_mutation(bob, theirs["id"], "M1", ["reference"])["runs"]
    in_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Not standalone",
            "sources": [{"signature_form": "cms", "container_id": mine["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": ["M12"],
            "verifiers": ["reference"],
        },
    ).json()
    response = alice.post("/api/runs/process")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["busy"] is False
    assert body["batch"]["executed"] == 1
    assert body["batch"]["queued_remaining"] == 0
    assert alice.get(f"/api/runs/{alice_run['id']}").json()["status"] == "finished"
    assert bob.get(f"/api/runs/{bob_run['id']}").json()["status"] == "queued"
    assert alice.get(f"/api/run-sets/{in_set['id']}").json()["status_counts"] == {"queued": 1}
    assert worker() == 2

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import text
from sqlmodel import Session

from coverage_api.testing import Browser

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


def test_manual_run_records_verdict_version_note_and_evidence(
    alice: Browser, cms_bytes: bytes
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M7", ["fixture-manual"])["runs"]
    assert run["status"] == "awaiting_manual"
    assert run["manual"] is True
    upload_id = alice.upload_evidence(run["id"], PNG, "screen.png", "image/png")
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result",
        json={
            "verdict": "valid",
            "tool_version": "Fixture 0.0.1",
            "note": "Shown as valid.",
            "evidence_upload_id": upload_id,
        },
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["status"] == "finished"
    assert detail["result"] == "missed"
    assert detail["manifest"]["manual"] is True
    assert detail["manifest"]["details"]["tool_version"] == "Fixture 0.0.1"
    assert detail["attachment"]["content_type"] == "image/png"
    download = alice.download(f"/api/runs/{run['id']}/attachment")
    assert download.content == PNG
    again = alice.post(
        f"/api/runs/{run['id']}/manual-result", json={"verdict": "valid", "tool_version": "1"}
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    ("name", "content", "media_type", "expected_code"),
    [
        ("shot.png", b"not really a png", "image/png", "unsupported_evidence"),
        ("shot.gif", b"GIF89a....", "image/gif", "invalid_request"),
        ("log.txt", b"\xff\xfe\x00binary", "text/plain", "unsupported_evidence"),
        ("page.html", b"<script>", "text/html", "invalid_request"),
    ],
)
def test_manual_evidence_must_be_png_jpeg_or_text(
    alice: Browser,
    cms_bytes: bytes,
    name: str,
    content: bytes,
    media_type: str,
    expected_code: str,
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M7", ["fixture-manual"])["runs"]
    ticket = alice.post(
        f"/api/runs/{run['id']}/evidence-uploads",
        json={"file_name": name, "size": len(content), "content_type": media_type},
    )
    if ticket.status_code != 201:
        assert ticket.status_code == 422
        assert ticket.json()["error"]["code"] == expected_code
        return
    info = ticket.json()
    sent = alice.put(info["upload_url"], content=content, headers=info["headers"])
    assert sent.status_code == 200
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result",
        json={"verdict": "invalid", "tool_version": "1", "evidence_upload_id": info["upload_id"]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == expected_code
    assert alice.get(f"/api/runs/{run['id']}").json()["status"] == "awaiting_manual"


def test_manual_result_cannot_be_recorded_for_an_automated_run(
    alice: Browser, cms_bytes: bytes
) -> None:
    source = alice.upload(cms_bytes)
    (run,) = create_mutation(alice, source["id"], "M1", ["reference"])["runs"]
    response = alice.post(
        f"/api/runs/{run['id']}/manual-result", json={"verdict": "valid", "tool_version": "1"}
    )
    assert response.status_code == 409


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

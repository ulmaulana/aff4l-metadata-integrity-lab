import csv
import datetime as dt
import io
import json
from collections.abc import Callable
from typing import Any

import pytest
from sqlmodel import Session, select

from coverage_api.context import ApiContext
from coverage_api.manage import seed_demo
from coverage_api.testing import Browser, fixture_container
from coverage_core.adapters import ReferenceAdapter
from coverage_core.digests import container_digest
from coverage_core.mutations import MutationId, Recipe
from coverage_core.profile import Profile
from coverage_core.runs import execute_run
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db.accounts import set_suspended
from coverage_db.models import User

pytestmark = pytest.mark.postgres


def full_run_set(alice: Browser, cms_bytes: bytes, raw_bytes: bytes) -> dict[str, Any]:
    cms = alice.upload(cms_bytes, "cms.aff4l")
    raw = alice.upload(raw_bytes, "raw.aff4l")
    response = alice.post(
        "/api/run-sets",
        json={
            "name": "Reference matrix",
            "sources": [
                {"signature_form": "cms", "container_id": cms["id"]},
                {"signature_form": "raw", "container_id": raw["id"]},
            ],
            "verifiers": ["reference"],
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def test_run_set_matrix_after_every_run_finishes(
    alice: Browser, cms_bytes: bytes, raw_bytes: bytes, worker: Callable[[], int]
) -> None:
    run_set = full_run_set(alice, cms_bytes, raw_bytes)
    assert run_set["run_count"] == 48
    assert run_set["status_counts"] == {"queued": 20, "pending": 28}
    assert run_set["plan"]["skipped"] == []
    assert len(run_set["plan"]["profiles"]) == 4
    assert worker() == 48
    matrix = alice.get(
        f"/api/run-sets/{run_set['id']}/matrix",
        params={"hash_algorithm": "sha256", "signature_form": "cms"},
    ).json()
    assert matrix["rows"] == [m.value for m in MutationId]
    assert matrix["columns"] == [
        {"key": "reference", "display_name": "Reference verifier", "version": "1.0.0"}
    ]
    (summary,) = matrix["column_summaries"]
    assert summary["baseline_verdict"] == "valid"
    assert summary["counts"] is True
    assert summary["supported"] == 11
    assert summary["detected"] + summary["missed"] + summary["errors"] == 11
    assert matrix["supported_total"] == 11
    assert matrix["source_digest"] == run_set["plan"]["sources"][0]["digest"]
    cells = {cell["mutation"]: cell for cell in matrix["cells"]}
    assert {cell["source_digest"] for cell in matrix["cells"]} == {matrix["source_digest"]}
    assert not any(cell["imported"] for cell in matrix["cells"])
    assert cells["M1"]["result"] == "detected"
    assert cells["M12"]["baseline_verdict"] == "valid"
    assert cells["M1"]["run_id"] is not None
    run = alice.get(f"/api/runs/{cells['M1']['run_id']}").json()
    assert run["run_set_id"] == run_set["id"]
    raw_matrix = alice.get(
        f"/api/run-sets/{run_set['id']}/matrix",
        params={"hash_algorithm": "sha512", "signature_form": "raw"},
    ).json()
    assert raw_matrix["profile"] == {"hash_algorithm": "sha512", "signature_form": "raw"}
    assert raw_matrix["source_digest"] == run_set["plan"]["sources"][1]["digest"]
    detail = alice.get(f"/api/run-sets/{run_set['id']}").json()
    assert detail["status_counts"] == {"finished": 48}


def test_export_csv_and_json_hold_every_manifest(
    alice: Browser, cms_bytes: bytes, raw_bytes: bytes, worker: Callable[[], int]
) -> None:
    run_set = full_run_set(alice, cms_bytes, raw_bytes)
    worker()
    exported = alice.get(f"/api/run-sets/{run_set['id']}/export.csv")
    assert exported.headers["content-type"].startswith("text/csv")
    assert "attachment" in exported.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(exported.text)))
    assert len(rows) == 48
    assert {row["verifier"] for row in rows} == {"reference"}
    document = json.loads(alice.get(f"/api/run-sets/{run_set['id']}/export.json").text)
    assert document["run_set"]["id"] == run_set["id"]
    assert len(document["runs"]) == 48
    assert document["runs"][0]["manifest"]["spec_revision"] == document["spec_revision"]
    events = alice.get("/api/account/export").json()["data"]["audit_events"]
    assert [e["details"]["format"] for e in events if e["action"] == "export"] == ["csv", "json"]


def test_run_set_skips_mutations_that_do_not_apply(alice: Browser) -> None:
    built = alice.post(
        "/api/containers/build", data={"signature": "cms", "secondary": "false"}
    ).json()
    response = alice.post(
        "/api/run-sets",
        json={
            "name": "No secondary store",
            "sources": [{"signature_form": "cms", "container_id": built["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": ["M3", "M4", "M12"],
            "verifiers": ["reference"],
        },
    ).json()
    assert response["run_count"] == 1
    assert {item["mutation"] for item in response["plan"]["skipped"]} == {"M3", "M4"}


def test_run_set_needs_one_source_per_form_and_a_source_for_each_profile(
    alice: Browser, cms_bytes: bytes
) -> None:
    cms = alice.upload(cms_bytes)
    duplicate = alice.post(
        "/api/run-sets",
        json={
            "name": "Two CMS sources",
            "sources": [
                {"signature_form": "cms", "container_id": cms["id"]},
                {"signature_form": "cms", "container_id": cms["id"]},
            ],
            "verifiers": ["reference"],
        },
    )
    assert duplicate.json()["error"]["code"] == "duplicate_source"
    missing = alice.post(
        "/api/run-sets",
        json={
            "name": "Raw profile, no raw source",
            "sources": [{"signature_form": "cms", "container_id": cms["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "raw"}],
            "verifiers": ["reference"],
        },
    )
    assert missing.status_code == 422
    assert "source" in missing.json()["error"]["message"]


def test_share_link_gives_read_only_access_until_revoked(
    alice: Browser,
    anonymous: Browser,
    cms_bytes: bytes,
    raw_bytes: bytes,
    worker: Callable[[], int],
) -> None:
    run_set = full_run_set(alice, cms_bytes, raw_bytes)
    worker()
    created = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={}).json()
    token = created["token"]
    assert created["allow_rerun"] is False
    listed = alice.get(f"/api/run-sets/{run_set['id']}/share-links").json()["links"]
    assert "token" not in listed[0]
    shared = anonymous.get("/api/shared/run-set", headers={"X-Share-Token": token}).json()
    assert shared["read_only"] is True
    assert shared["run_set"]["id"] == run_set["id"]
    matrix = anonymous.get("/api/shared/matrix", headers={"X-Share-Token": token}).json()
    assert matrix["column_summaries"][0]["supported"] == 11
    runs = anonymous.get(
        "/api/shared/runs", params={"limit": 5}, headers={"X-Share-Token": token}
    ).json()
    assert runs["total"] == 48
    run_id = runs["items"][0]["id"]
    detail = anonymous.get(f"/api/shared/runs/{run_id}", headers={"X-Share-Token": token}).json()
    assert detail["manifest"] is not None
    assert (
        anonymous.get("/api/shared/export.csv", headers={"X-Share-Token": token}).status_code == 200
    )
    source_id = run_set["plan"]["sources"][0]["container_id"]
    download = anonymous.download(
        f"/api/shared/containers/{source_id}/download", headers={"X-Share-Token": token}
    )
    assert download == cms_bytes
    other = alice.upload(cms_bytes, "unrelated.aff4l")
    unrelated = anonymous.get(
        f"/api/shared/containers/{other['id']}/download", headers={"X-Share-Token": token}
    )
    assert unrelated.status_code == 404
    revoked = alice.delete(f"/api/run-sets/{run_set['id']}/share-links/{created['id']}").json()
    assert revoked["active"] is False
    gone = anonymous.get("/api/shared/run-set", headers={"X-Share-Token": token})
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "share_link_invalid"


def test_examiner_rerun_is_appended_attributed_and_counted_against_the_examiner(
    alice: Browser,
    bob: Browser,
    anonymous: Browser,
    cms_bytes: bytes,
    raw_bytes: bytes,
    worker: Callable[[], int],
) -> None:
    run_set = full_run_set(alice, cms_bytes, raw_bytes)
    worker()
    read_only = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={}).json()["token"]
    rerun_ok = alice.post(
        f"/api/run-sets/{run_set['id']}/share-links", json={"allow_rerun": True}
    ).json()["token"]
    run_id = anonymous.get("/api/shared/runs", headers={"X-Share-Token": rerun_ok}).json()["items"][
        0
    ]["id"]
    refused = bob.post(f"/api/shared/runs/{run_id}/rerun", headers={"X-Share-Token": read_only})
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "rerun_not_allowed"
    unsigned = anonymous.post(
        f"/api/shared/runs/{run_id}/rerun", headers={"X-Share-Token": rerun_ok}
    )
    assert unsigned.status_code == 401
    accepted = bob.post(f"/api/shared/runs/{run_id}/rerun", headers={"X-Share-Token": rerun_ok})
    assert accepted.status_code == 201, accepted.text
    new_run = accepted.json()
    assert new_run["run_set_id"] == run_set["id"]
    assert new_run["requested_by_owner"] is False
    assert new_run["rerun_of_id"] == run_id
    assert bob.get("/api/account").json()["usage"]["runs_today"] == 1
    assert alice.get("/api/account").json()["usage"]["runs_today"] == 48
    assert bob.get(f"/api/runs/{new_run['id']}").status_code == 404  # not bob's data
    worker()
    shared = anonymous.get("/api/shared/run-set", headers={"X-Share-Token": rerun_ok}).json()
    assert shared["run_set"]["run_count"] == 49


def test_share_links_stop_when_the_owner_is_suspended(
    alice: Browser, anonymous: Browser, cms_bytes: bytes, db: Session
) -> None:
    source = alice.upload(cms_bytes)
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Suspended owner",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "mutations": ["M12"],
            "verifiers": ["reference"],
        },
    ).json()
    token = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={}).json()["token"]
    user = db.exec(select(User).where(User.username == "alice")).one()
    set_suspended(db, user.id, True, dt.datetime.now(dt.UTC))
    db.commit()
    assert anonymous.get("/api/shared/run-set", headers={"X-Share-Token": token}).status_code == 404


def test_deleting_a_run_set_removes_its_runs_and_links(
    alice: Browser, anonymous: Browser, cms_bytes: bytes
) -> None:
    source = alice.upload(cms_bytes)
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Short lived",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "mutations": ["M1", "M12"],
            "verifiers": ["reference"],
        },
    ).json()
    token = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={}).json()["token"]
    assert alice.delete(f"/api/run-sets/{run_set['id']}").status_code == 204
    assert alice.get(f"/api/run-sets/{run_set['id']}").status_code == 404
    assert alice.get("/api/runs").json()["total"] == 0
    assert anonymous.get("/api/shared/run-set", headers={"X-Share-Token": token}).status_code == 404
    assert alice.get(f"/api/containers/{source['id']}").status_code == 200


def test_process_runs_only_this_run_set_now(
    alice: Browser, cms_bytes: bytes, worker: Callable[[], int]
) -> None:
    source = alice.upload(cms_bytes)
    plan = {
        "sources": [{"signature_form": "cms", "container_id": source["id"]}],
        "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
        "mutations": ["M1", "M12"],
        "verifiers": ["reference"],
    }
    first = alice.post("/api/run-sets", json={"name": "First", **plan}).json()
    second = alice.post("/api/run-sets", json={"name": "Second", **plan}).json()
    processed = alice.post(f"/api/run-sets/{first['id']}/process")
    assert processed.status_code == 200, processed.text
    body = processed.json()
    assert body["batch"]["executed"] == 2
    assert body["run_set"]["status_counts"] == {"finished": 2}
    assert alice.get(f"/api/run-sets/{second['id']}").json()["status_counts"] == {"queued": 2}
    idle = alice.post(f"/api/run-sets/{first['id']}/process").json()
    assert idle["batch"]["executed"] == 0
    assert worker() == 2
    events = alice.get("/api/account/export").json()["data"]["audit_events"]
    assert [e["details"] for e in events if e["action"] == "process"] == [
        {"executed": 2},
        {"executed": 0},
    ]


def relabelled_reference_manifest(browser: Browser, item: dict[str, Any]) -> dict[str, Any]:
    """Fixture: the reference verifier's real report on the mutated container,
    relabelled as the aff4-forensic adapter to exercise the import path (the
    same stand-in packages/core and packages/db use). It is not aff4-forensic
    output."""
    run = browser.get(f"/api/runs/{item['run_id']}").json()
    mutation = browser.get(f"/api/mutations/{run['mutation_id']}").json()
    data = browser.download(f"/api/containers/{mutation['mutated_container_id']}/download")
    assert container_digest(data) == item["mutated_digest"]
    profile = Profile(
        HashAlgorithm(item["profile"]["hash_algorithm"]),
        SignatureForm(item["profile"]["signature_form"]),
    )
    manifest = execute_run(ReferenceAdapter(), Recipe.from_dict(item["recipe"]), data, profile)
    exported: dict[str, Any] = json.loads(json.dumps(manifest.to_dict()))
    exported.update(
        verifier=item["verifier"], verifier_name=item["verifier"], verifier_version="0.1.2"
    )
    return exported


def test_import_plan_and_import_of_manifests_made_outside_the_service(
    alice: Browser, bob: Browser, cms_bytes: bytes, worker: Callable[[], int]
) -> None:
    source = alice.upload(cms_bytes)
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "aff4-forensic in CI",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": ["M1", "M12"],
            "verifiers": ["reference", "aff4-forensic"],
        },
    ).json()
    assert run_set["status_counts"] == {"queued": 2, "awaiting_import": 2}
    in_service = {v["key"]: v["in_service"] for v in run_set["plan"]["verifiers"]}
    assert in_service == {"reference": True, "aff4-forensic": False}
    assert worker() == 2  # the batch never runs aff4-forensic in the service
    plan = alice.get(f"/api/run-sets/{run_set['id']}/import-plan").json()
    assert plan["run_set_id"] == run_set["id"]
    items = plan["items"]
    assert [item["recipe"]["mutation"] for item in items] == ["M1", "M12"]
    assert {item["verifier"] for item in items} == {"aff4-forensic"}
    assert {item["verifier_version"] for item in items} == {"0.1.2"}
    assert {item["source_digest"] for item in items} == {source["digest"]}
    assert items[0]["profile"] == {"hash_algorithm": "sha256", "signature_form": "cms"}
    manifests = [relabelled_reference_manifest(alice, item) for item in items]
    tampered = dict(manifests[0], container_digest="0" * 64)
    refused = alice.post(
        f"/api/run-sets/{run_set['id']}/imports", json={"manifests": [tampered, manifests[1]]}
    )
    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "import_rejected"
    assert error["details"] == {
        "problems": [{"index": 0, "reason": "the mutated container differs"}]
    }
    assert len(alice.get(f"/api/run-sets/{run_set['id']}/import-plan").json()["items"]) == 2
    foreign = bob.post(f"/api/run-sets/{run_set['id']}/imports", json={"manifests": manifests})
    assert foreign.status_code == 404
    imported = alice.post(f"/api/run-sets/{run_set['id']}/imports", json={"manifests": manifests})
    assert imported.status_code == 200, imported.text
    runs = imported.json()["imported"]
    assert {run["status"] for run in runs} == {"finished"}
    assert all(run["imported"] for run in runs)
    assert alice.get(f"/api/run-sets/{run_set['id']}/import-plan").json()["items"] == []
    again = alice.post(f"/api/run-sets/{run_set['id']}/imports", json={"manifests": manifests})
    assert again.status_code == 422
    matrix = alice.get(f"/api/run-sets/{run_set['id']}/matrix").json()
    columns = {column["key"]: column for column in matrix["columns"]}
    assert columns["aff4-forensic"]["version"] == "0.1.2"
    by_verifier = {(c["verifier"], c["mutation"]): c for c in matrix["cells"]}
    assert by_verifier[("aff4-forensic", "M1")]["imported"] is True
    assert by_verifier[("reference", "M1")]["imported"] is False
    # recomputed here from aff4-forensic 0.1.2's capability table, which supports none
    # of the protections M1 targets
    assert by_verifier[("aff4-forensic", "M1")]["result"] == "not_supported"
    assert by_verifier[("aff4-forensic", "M12")]["baseline_verdict"] == "valid"
    detail = alice.get(f"/api/run-sets/{run_set['id']}").json()
    assert detail["status_counts"] == {"finished": 4}
    events = alice.get("/api/account/export").json()["data"]["audit_events"]
    assert [e["action"] for e in events].count("import") == 1


def test_import_refuses_what_is_not_a_manifest(alice: Browser, cms_bytes: bytes) -> None:
    source = alice.upload(cms_bytes)
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Not manifests",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": ["M12"],
            "verifiers": ["aff4-forensic"],
        },
    ).json()
    response = alice.post(
        f"/api/run-sets/{run_set['id']}/imports", json={"manifests": [{"mutation": "M12"}]}
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"]["problems"][0]["index"] == 0
    too_big = alice.post(
        f"/api/run-sets/{run_set['id']}/imports",
        content=b'{"manifests": [{"x": "' + b"a" * (4 * 1024 * 1024 + 10) + b'"}]}',
        headers={"Content-Type": "application/json"},
    )
    assert too_big.status_code == 413


def test_demo_run_set_is_public_read_only_and_flagged(
    anonymous: Browser,
    alice: Browser,
    admin_browser: Browser,
    context: ApiContext,
    worker: Callable[[], int],
) -> None:
    missing = anonymous.get("/api/demo")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "demo_unavailable"
    seeded = seed_demo(context)
    assert seeded["runs"] == 4 * 12 * len(context.adapters())
    assert worker() == 48  # only the reference verifier runs in the service
    demo = anonymous.get("/api/demo").json()
    demo_id = demo["run_set"]["id"]
    assert demo_id == seeded["run_set_id"]
    assert demo["demonstration"] is True
    assert demo["read_only"] is True
    assert "Demonstration data" in demo["notice"]
    assert demo["run_set"]["is_demo"] is True
    matrix = anonymous.get("/api/demo/matrix").json()
    summaries = {summary["verifier"]: summary for summary in matrix["column_summaries"]}
    assert summaries["reference"]["baseline_verdict"] == "valid"
    runs = anonymous.get("/api/demo/runs", params={"verifier": "reference"}).json()
    assert runs["total"] == 48
    assert anonymous.get(f"/api/demo/runs/{runs['items'][0]['id']}").status_code == 200
    assert anonymous.get("/api/demo/export.json").status_code == 200
    source_id = demo["run_set"]["plan"]["sources"][0]["container_id"]
    data = anonymous.download(f"/api/demo/containers/{source_id}/download")
    assert data.startswith(b"PK")
    private = alice.upload(fixture_container(SignatureForm.CMS, seed="private"))
    assert anonymous.get(f"/api/demo/containers/{private['id']}/download").status_code == 404
    assert alice.get(f"/api/run-sets/{demo_id}").status_code == 404
    assert alice.get(f"/api/run-sets/{demo_id}/import-plan").status_code == 404
    plan = admin_browser.get(f"/api/run-sets/{demo_id}/import-plan").json()
    # aff4-forensic, factum-rs-library and gemino-library runs wait for the CI import
    assert len(plan["items"]) == 3 * 48
    assert {item["verifier"] for item in plan["items"]} == {
        "aff4-forensic",
        "factum-rs-library",
        "gemino-library",
    }
    reseeded = seed_demo(context)
    assert reseeded["previous_removed"] == 1
    assert anonymous.get("/api/demo").json()["run_set"]["id"] == reseeded["run_set_id"]

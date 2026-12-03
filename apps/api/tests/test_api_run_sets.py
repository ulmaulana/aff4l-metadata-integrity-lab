import csv
import datetime as dt
import io
import json
from collections.abc import Callable
from typing import Any

import pytest
from sqlmodel import Session, select

from coverage_api.context import ApiContext
from coverage_api.testing import Browser, fixture_container
from coverage_core.adapters import ReferenceAdapter
from coverage_core.builder import BuildOptions, SignatureOptions, sample_files
from coverage_core.mutations import MutationId
from coverage_core.pki import KeyType
from coverage_core.profile import ALL_PROFILES
from coverage_core.spec import SignatureForm
from coverage_db.accounts import ensure_system_user, set_suspended
from coverage_db.enums import ContainerOrigin
from coverage_db.models import User
from coverage_db.operations import RunSetRequest, build_and_store, create_run_set, store_upload
from coverage_db.storage import unit_of_work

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
    shared = anonymous.get("/api/shared/run-set", params={"token": token}).json()
    assert shared["read_only"] is True
    assert shared["run_set"]["id"] == run_set["id"]
    matrix = anonymous.get("/api/shared/matrix", params={"token": token}).json()
    assert matrix["column_summaries"][0]["supported"] == 11
    runs = anonymous.get("/api/shared/runs", params={"token": token, "limit": 5}).json()
    assert runs["total"] == 48
    run_id = runs["items"][0]["id"]
    detail = anonymous.get(f"/api/shared/runs/{run_id}", params={"token": token}).json()
    assert detail["manifest"] is not None
    assert anonymous.get("/api/shared/export.csv", params={"token": token}).status_code == 200
    source_id = run_set["plan"]["sources"][0]["container_id"]
    download = anonymous.download(
        f"/api/shared/containers/{source_id}/download", params={"token": token}
    )
    assert download.content == cms_bytes
    other = alice.upload(cms_bytes, "unrelated.aff4l")
    unrelated = anonymous.get(
        f"/api/shared/containers/{other['id']}/download", params={"token": token}
    )
    assert unrelated.status_code == 404
    revoked = alice.delete(f"/api/run-sets/{run_set['id']}/share-links/{created['id']}").json()
    assert revoked["active"] is False
    gone = anonymous.get("/api/shared/run-set", params={"token": token})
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
    run_id = anonymous.get("/api/shared/runs", params={"token": rerun_ok}).json()["items"][0]["id"]
    refused = bob.post(f"/api/shared/runs/{run_id}/rerun", params={"token": read_only})
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "rerun_not_allowed"
    unsigned = anonymous.post(f"/api/shared/runs/{run_id}/rerun", params={"token": rerun_ok})
    assert unsigned.status_code == 401
    accepted = bob.post(f"/api/shared/runs/{run_id}/rerun", params={"token": rerun_ok})
    assert accepted.status_code == 201, accepted.text
    new_run = accepted.json()
    assert new_run["run_set_id"] == run_set["id"]
    assert new_run["requested_by_owner"] is False
    assert new_run["rerun_of_id"] == run_id
    assert bob.get("/api/account").json()["usage"]["runs_today"] == 1
    assert alice.get("/api/account").json()["usage"]["runs_today"] == 48
    assert bob.get(f"/api/runs/{new_run['id']}").status_code == 404  # not bob's data
    worker()
    shared = anonymous.get("/api/shared/run-set", params={"token": rerun_ok}).json()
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
    user = db.exec(select(User).where(User.subject == "1001")).one()
    set_suspended(db, user.id, True, dt.datetime.now(dt.UTC))
    db.commit()
    assert anonymous.get("/api/shared/run-set", params={"token": token}).status_code == 404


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
    assert anonymous.get("/api/shared/run-set", params={"token": token}).status_code == 404
    assert alice.get(f"/api/containers/{source['id']}").status_code == 200


def seed_demo(context: ApiContext, db: Session) -> int:
    """What the worker does to seed the demonstration run set, here with fixture containers."""
    now = dt.datetime.now(dt.UTC)
    system = ensure_system_user(db, now)
    db.commit()
    with unit_of_work(db, context.store) as files:
        cms = store_upload(
            db,
            files,
            owner_id=system.id,
            data=fixture_container(SignatureForm.CMS, seed="demo-fixture-cms"),
            display_name="demo cms",
            now=now,
            quota=None,
        )
        raw = build_and_store(
            db,
            files,
            owner_id=system.id,
            options=BuildOptions(
                files=sample_files(),
                signature=SignatureOptions(SignatureForm.RAW, key_type=KeyType.ECDSA_P256),
            ),
            display_name="demo raw",
            now=now,
            quota=None,
        )
        assert raw.origin is ContainerOrigin.BUILT
        created = create_run_set(
            db,
            files,
            context.deferrer,
            owner_id=system.id,
            request=RunSetRequest(
                name="Demonstration",
                sources={SignatureForm.CMS: cms, SignatureForm.RAW: raw},
                profiles=ALL_PROFILES,
                mutations=tuple(MutationId),
                adapters=[ReferenceAdapter()],
            ),
            now=now,
            quota=None,
            is_demo=True,
        )
    return created.run_set.id


def test_demo_run_set_is_public_read_only_and_flagged(
    anonymous: Browser,
    alice: Browser,
    context: ApiContext,
    db: Session,
    worker: Callable[[], int],
) -> None:
    missing = anonymous.get("/api/demo")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "demo_unavailable"
    demo_id = seed_demo(context, db)
    worker()
    demo = anonymous.get("/api/demo").json()
    assert demo["demonstration"] is True
    assert demo["read_only"] is True
    assert "Demonstration data" in demo["notice"]
    assert demo["run_set"]["id"] == demo_id
    assert demo["run_set"]["is_demo"] is True
    matrix = anonymous.get("/api/demo/matrix").json()
    assert matrix["column_summaries"][0]["baseline_verdict"] == "valid"
    runs = anonymous.get("/api/demo/runs").json()
    assert runs["total"] == 48
    assert anonymous.get(f"/api/demo/runs/{runs['items'][0]['id']}").status_code == 200
    assert anonymous.get("/api/demo/export.json").status_code == 200
    source_id = demo["run_set"]["plan"]["sources"][0]["container_id"]
    assert anonymous.download(f"/api/demo/containers/{source_id}/download").status_code == 200
    private = alice.upload(fixture_container(SignatureForm.CMS, seed="private"))
    assert anonymous.get(f"/api/demo/containers/{private['id']}/download").status_code == 404
    assert alice.get(f"/api/run-sets/{demo_id}").status_code == 404


def test_run_set_process_and_manifest_import(alice: Browser, cms_bytes: bytes) -> None:
    from coverage_core.adapters import Aff4ForensicAdapter
    from coverage_core.adapters.base import AdapterOutcome
    from coverage_core.mutations import Recipe
    from coverage_core.profile import Profile
    from coverage_core.runs import build_manifest

    source = alice.upload(cms_bytes, "cms.aff4l")
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Mixed automated and imported",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": ["M12", "M1"],
            "verifiers": ["reference", "aff4-forensic"],
        },
    ).json()
    processed = alice.post(f"/api/run-sets/{run_set['id']}/process")
    assert processed.status_code == 200, processed.text
    assert processed.json()["batch"]["executed"] == 2
    assert processed.json()["run_set"]["status_counts"] == {"finished": 2, "awaiting_import": 2}

    plan = alice.get(f"/api/run-sets/{run_set['id']}/import-plan").json()
    assert len(plan["items"]) == 2
    adapter = Aff4ForensicAdapter()
    now = dt.datetime.now(dt.UTC)
    manifests = [
        build_manifest(
            adapter,
            Recipe.from_dict(item["recipe"]),
            item["mutated_digest"],
            Profile.from_dict(item["profile"]),
            AdapterOutcome.failure("no aff4:ImageStream found in metadata"),
            started_at=now,
            finished_at=now,
        ).to_dict()
        for item in plan["items"]
    ]
    imported = alice.post(f"/api/run-sets/{run_set['id']}/imports", json={"manifests": manifests})
    assert imported.status_code == 200, imported.text
    assert len(imported.json()["imported"]) == 2
    assert all(run["imported"] is True for run in imported.json()["imported"])
    assert alice.get(f"/api/run-sets/{run_set['id']}/import-plan").json()["items"] == []

    # Rejects re-import when no run waits for import.
    again = alice.post(f"/api/run-sets/{run_set['id']}/imports", json={"manifests": manifests[:1]})
    assert again.status_code == 422
    assert again.json()["error"]["code"] == "import_rejected"

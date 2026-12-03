import datetime as dt
import io
import zipfile

import pytest
from cryptography.hazmat.primitives import serialization

from coverage_api.testing import Browser
from coverage_core.digests import container_digest
from coverage_core.limits import DEFAULT_LIMITS
from coverage_core.pki import KeyType, generate_test_chain
from coverage_core.verifier import VerificationPolicy, verify
from coverage_core.zipio import read_container
from coverage_db.storage import LocalObjectStore

pytestmark = pytest.mark.postgres


def _attempt_upload(alice: Browser, name: str, data: bytes) -> tuple[int, dict[str, object]]:
    ticket = alice.post("/api/containers/uploads", json={"file_name": name, "size": len(data)})
    if ticket.status_code != 201:
        return ticket.status_code, ticket.json()
    info = ticket.json()
    sent = alice.put(info["upload_url"], content=data, headers=info["headers"])
    if sent.status_code != 200:
        return sent.status_code, sent.json()
    completed = alice.post(f"/api/containers/uploads/{info['upload_id']}/complete")
    return completed.status_code, completed.json()


def test_upload_stores_the_container_privately_for_14_days(
    alice: Browser, cms_bytes: bytes, store: LocalObjectStore
) -> None:
    body = alice.upload(cms_bytes, name="../../evil/../fixture.aff4l")
    assert body["origin"] == "uploaded"
    assert body["digest"] == container_digest(cms_bytes)
    assert body["signature_form"] == "cms"
    assert body["display_name"] == "fixture.aff4l"
    created = dt.datetime.fromisoformat(body["created_at"])
    assert dt.datetime.fromisoformat(body["expires_at"]) == created + dt.timedelta(days=14)
    stored = list(store.list_objects())
    assert len(stored) == 1
    assert "evil" not in stored[0].key
    download = alice.download(f"/api/containers/{body['id']}/download")
    assert download.content == cms_bytes
    assert download.headers["content-type"] == "application/zip"
    assert "fixture" not in download.headers["content-disposition"]


@pytest.mark.parametrize("name", ["container.exe", "container", "image.E01"])
def test_upload_needs_a_container_file_name(alice: Browser, cms_bytes: bytes, name: str) -> None:
    status, body = _attempt_upload(alice, name, cms_bytes)
    assert status == 422
    assert body["error"]["code"] == "unsupported_file_type"  # type: ignore[index]


def test_upload_that_is_not_a_zip_names_the_failed_step(
    alice: Browser, store: LocalObjectStore
) -> None:
    status, body = _attempt_upload(alice, "x.zip", b"plain text")
    assert status == 422
    error = body["error"]
    assert isinstance(error, dict)
    assert error["code"] == "container_rejected"
    assert error["details"] == {"reason": "not_zip"}
    assert str(error["message"]).startswith("Reading the container failed")
    assert list(store.list_objects()) == []


def test_upload_above_the_member_limit_is_rejected(alice: Browser) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for index in range(2001):
            archive.writestr(f"m{index}", b"")
    status, body = _attempt_upload(alice, "many.zip", buffer.getvalue())
    assert status == 422
    assert body["error"]["details"] == {"reason": "too_many_members"}  # type: ignore[index]


def test_upload_above_25_mb_is_refused(alice: Browser) -> None:
    response = alice.post(
        "/api/containers/uploads",
        json={"file_name": "big.zip", "size": 25 * 1024 * 1024 + 1},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "upload_too_large"


def test_request_bodies_above_the_route_limit_are_refused(alice: Browser) -> None:
    json_body = alice.post(
        "/api/mutations",
        content=b'{"x": "' + b"a" * (1024 * 1024 + 10) + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert json_body.status_code == 413
    assert json_body.json()["error"]["code"] == "request_too_large"


@pytest.mark.parametrize(
    ("signature", "expected"), [("cms", "cms"), ("raw", "raw"), ("none", None)]
)
def test_builder_makes_a_container_the_reference_verifier_accepts(
    alice: Browser, signature: str, expected: str | None
) -> None:
    response = alice.post(
        "/api/containers/build",
        data={"signature": signature, "key_type": "ecdsa-p256", "secondary": "true"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["origin"] == "built"
    assert body["expires_at"] is None
    assert body["signature_form"] == expected
    assert body["build_summary"]["hash_algorithms"] == ["sha256", "sha512"]
    data = alice.download(f"/api/containers/{body['id']}/download").content
    assert verify(read_container(data), VerificationPolicy()).valid


def test_builder_takes_uploaded_files_and_options(alice: Browser) -> None:
    response = alice.post(
        "/api/containers/build",
        data={
            "signature": "raw",
            "key_type": "ecdsa-p256",
            "secondary": "false",
            "hash_algorithms": ["sha512"],
            "name": "Uploaded files",
        },
        files=[
            ("files", ("notes.txt", b"fixture evidence one\n", "text/plain")),
            ("files", ("dir/sub/data.bin", b"\x00\x01fixture", "application/octet-stream")),
        ],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["display_name"] == "Uploaded files"
    assert body["build_summary"]["secondary"] is False
    assert body["build_summary"]["hash_algorithms"] == ["sha512"]
    inspection = alice.get(f"/api/containers/{body['id']}/inspection").json()
    assert sum(1 for m in inspection["inspection"]["members"] if m["role"] == "evidence") == 2
    assert "data.bin" in inspection["sources"][0]["text"]
    assert "dir/sub" not in inspection["sources"][0]["text"]


def test_builder_signs_with_an_uploaded_chain_and_key_without_storing_the_key(
    alice: Browser, store: LocalObjectStore
) -> None:
    material = generate_test_chain(
        KeyType.ECDSA_P256, "API fixture", dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    )
    key_pem = material.key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"fixture-password"),
    )
    response = alice.post(
        "/api/containers/build",
        data={"signature": "cms", "key_password": "fixture-password"},
        files={
            "chain_pem": ("chain.pem", material.chain_pem(), "application/x-pem-file"),
            "key_pem": ("key.pem", key_pem, "application/x-pem-file"),
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["build_summary"]["signer_generated"] is False
    for stored in store.list_objects():
        content = store.get(stored.key, max_bytes=DEFAULT_LIMITS.max_container_bytes)
        assert key_pem not in content
        assert b"PRIVATE KEY" not in content
    exported = alice.get("/api/account/export").text
    assert "PRIVATE KEY" not in exported


def test_builder_reports_unusable_signing_material(alice: Browser) -> None:
    material = generate_test_chain(
        KeyType.ECDSA_P256, "API fixture", dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    )
    other = generate_test_chain(
        KeyType.ECDSA_P256, "API other", dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    )
    other_key = other.key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    mismatched = alice.post(
        "/api/containers/build",
        data={"signature": "raw"},
        files={
            "chain_pem": ("chain.pem", material.chain_pem(), "application/x-pem-file"),
            "key_pem": ("key.pem", other_key, "application/x-pem-file"),
        },
    )
    assert mismatched.status_code == 422
    assert mismatched.json()["error"]["code"] == "signing_material_invalid"
    assert "PRIVATE" not in mismatched.text
    half = alice.post(
        "/api/containers/build",
        data={"signature": "raw"},
        files={"chain_pem": ("chain.pem", material.chain_pem(), "application/x-pem-file")},
    )
    assert half.json()["error"]["code"] == "signing_material_incomplete"


def test_inspector_shows_members_checks_digest_grid_and_sources(
    alice: Browser, cms_bytes: bytes
) -> None:
    container = alice.upload(cms_bytes)
    body = alice.get(f"/api/containers/{container['id']}/inspection").json()
    assert "real case evidence" in body["notice"]
    assert body["inspection"]["digest"] == container_digest(cms_bytes)
    assert len(body["inspection"]["digest_bits"]) == 256
    roles = {member["role"] for member in body["inspection"]["members"]}
    assert {"primary_metadata", "secondary_metadata", "hash_file", "signature"} <= roles
    verification = body["verification"]
    assert verification["valid"] is True
    kinds = {check["kind"] for check in verification["checks"]}
    assert {"primary_hash", "secondary_hash", "signature", "chain"} <= kinds
    assert all(check["label"] in {"Match", "Valid"} for check in verification["checks"])
    sources = {source["member"]: source for source in body["sources"]}
    assert "information.turtle" in sources
    assert sources["information.turtle"]["line_count"] > 5


def test_editable_fields_and_applicability(alice: Browser, cms_bytes: bytes) -> None:
    container = alice.upload(cms_bytes)
    fields = alice.get(
        f"/api/containers/{container['id']}/fields", params={"member": "information.turtle"}
    ).json()["fields"]
    assert any(field["kind"] == "string" for field in fields)
    missing = alice.get(
        f"/api/containers/{container['id']}/fields", params={"member": "no.such.member"}
    )
    assert missing.status_code == 409
    applicability = alice.get(
        f"/api/containers/{container['id']}/applicability",
        params={"hash_algorithm": "sha512", "signature_form": "cms"},
    ).json()
    assert applicability["profile"] == {"hash_algorithm": "sha512", "signature_form": "cms"}
    assert all(item["applicable"] for item in applicability["items"])
    assert len(applicability["items"]) == 12


def test_containers_list_by_origin_and_delete(alice: Browser, cms_bytes: bytes) -> None:
    uploaded = alice.upload(cms_bytes)
    alice.post("/api/containers/build", data={"signature": "none"})
    assert alice.get("/api/containers").json()["total"] == 2
    assert alice.get("/api/containers", params={"origin": "built"}).json()["total"] == 1
    assert alice.delete(f"/api/containers/{uploaded['id']}").status_code == 204
    assert alice.get(f"/api/containers/{uploaded['id']}").status_code == 404
    assert alice.delete(f"/api/containers/{uploaded['id']}").status_code == 404


def test_storage_quota_is_reported_in_plain_words(
    alice: Browser, cms_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from coverage_api.context import ApiContext
    from coverage_db.quotas import QuotaLimits

    context: ApiContext = alice.client.app.state.context  # type: ignore[attr-defined]
    monkeypatch.setattr(context, "quotas", QuotaLimits(storage_bytes=len(cms_bytes) + 100))
    alice.upload(cms_bytes)
    status, body = _attempt_upload(alice, "x.aff4l", cms_bytes)
    assert status == 409
    error = body["error"]
    assert isinstance(error, dict)
    assert error["code"] == "quota_exceeded"
    assert error["details"]["kind"] == "storage"
    assert str(error["message"]).startswith("Storage quota reached")
    usage = alice.get("/api/account").json()["usage"]
    assert usage["storage_bytes"] == len(cms_bytes)

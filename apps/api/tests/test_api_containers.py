import datetime as dt
import io
import zipfile

import httpx
import pytest
from cryptography.hazmat.primitives import serialization

from coverage_api.testing import Browser, Clock
from coverage_core.digests import container_digest
from coverage_core.pki import KeyType, generate_test_chain
from coverage_core.verifier import VerificationPolicy, verify
from coverage_core.zipio import read_container
from coverage_db.storage import LocalObjectStore

pytestmark = pytest.mark.postgres

MIB = 1024 * 1024


def _start(browser: Browser, name: str, size: int) -> dict[str, object]:
    response = browser.post("/api/containers/uploads", json={"file_name": name, "size": size})
    assert response.status_code == 201, response.text
    ticket: dict[str, object] = response.json()
    return ticket


def _complete(browser: Browser, ticket: dict[str, object]) -> httpx.Response:
    return browser.post(f"/api/containers/uploads/{ticket['upload_id']}/complete")


def _stored(store: LocalObjectStore) -> list[str]:
    return sorted(item.key for item in store.list_objects())


def test_upload_goes_to_storage_and_is_kept_privately_for_14_days(
    alice: Browser, cms_bytes: bytes, store: LocalObjectStore
) -> None:
    ticket = _start(alice, "../../evil/../fixture.aff4l", len(cms_bytes))
    assert ticket["method"] == "PUT"
    assert str(ticket["upload_url"]).startswith("/api/storage/local/")
    assert ticket["max_bytes"] == 25 * MIB
    assert ticket["headers"] == {"Content-Type": "application/zip"}
    assert alice.send_to_signed_url(ticket, cms_bytes).status_code == 204
    completed = _complete(alice, ticket)
    assert completed.status_code == 201, completed.text
    body = completed.json()
    assert body["origin"] == "uploaded"
    assert body["digest"] == container_digest(cms_bytes)
    assert body["signature_form"] == "cms"
    assert body["display_name"] == "fixture.aff4l"
    created = dt.datetime.fromisoformat(body["created_at"])
    assert dt.datetime.fromisoformat(body["expires_at"]) == created + dt.timedelta(days=14)
    keys = _stored(store)
    assert len(keys) == 1
    assert "evil" not in keys[0]
    assert "fixture" not in keys[0]
    ticket_out = alice.get(f"/api/containers/{body['id']}/download").json()
    assert ticket_out["method"] == "GET"
    assert ticket_out["url"].startswith("/api/storage/local/")
    assert ticket_out["file_name"].startswith(f"container-{body['id']}-")
    file = alice.get(ticket_out["url"])
    assert file.content == cms_bytes
    assert file.headers["content-type"] == "application/zip"
    assert "fixture" not in file.headers["content-disposition"]
    assert alice.download(f"/api/containers/{body['id']}/download") == cms_bytes


def test_an_upload_completes_only_once(alice: Browser, cms_bytes: bytes) -> None:
    ticket = _start(alice, "x.aff4l", len(cms_bytes))
    assert alice.send_to_signed_url(ticket, cms_bytes).status_code == 204
    assert alice.send_to_signed_url(ticket, cms_bytes).status_code == 409
    assert _complete(alice, ticket).status_code == 201
    again = _complete(alice, ticket)
    assert again.status_code == 404


def test_completing_before_the_file_arrives_is_reported(alice: Browser) -> None:
    ticket = _start(alice, "x.zip", 100)
    response = _complete(alice, ticket)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "upload_missing"


@pytest.mark.parametrize("name", ["container.exe", "container", "image.E01"])
def test_upload_needs_a_container_file_name(alice: Browser, name: str) -> None:
    response = alice.post("/api/containers/uploads", json={"file_name": name, "size": 100})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_file_type"


def test_upload_that_is_not_a_zip_names_the_failed_step(
    alice: Browser, store: LocalObjectStore
) -> None:
    ticket = _start(alice, "x.zip", 10)
    alice.send_to_signed_url(ticket, b"plain text")
    response = _complete(alice, ticket)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "container_rejected"
    assert error["details"] == {"reason": "not_zip"}
    assert error["message"].startswith("Reading the container failed")
    assert _stored(store) == []  # the refused object is deleted
    assert _complete(alice, ticket).status_code == 404


def test_upload_above_the_member_limit_is_rejected(alice: Browser) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for index in range(2001):
            archive.writestr(f"m{index}", b"")
    data = buffer.getvalue()
    ticket = _start(alice, "many.zip", len(data))
    alice.send_to_signed_url(ticket, data)
    response = _complete(alice, ticket)
    assert response.status_code == 422
    assert response.json()["error"]["details"] == {"reason": "too_many_members"}


def test_upload_above_25_mb_is_refused_before_and_after_the_transfer(
    alice: Browser, store: LocalObjectStore
) -> None:
    announced = alice.post(
        "/api/containers/uploads", json={"file_name": "big.zip", "size": 25 * MIB + 1}
    )
    assert announced.status_code == 413
    assert announced.json()["error"]["code"] == "upload_too_large"
    ticket = _start(alice, "small.zip", 10)
    sent = alice.send_to_signed_url(ticket, b"\0" * (25 * MIB + 1))
    assert sent.status_code == 413  # the signed URL carries the limit
    assert sent.json()["error"]["code"] == "upload_too_large"
    assert _stored(store) == []


def test_request_bodies_above_the_route_limit_are_refused(alice: Browser) -> None:
    ticket = _start(alice, "huge.zip", 10)
    huge = alice.send_to_signed_url(ticket, b"\0" * (27 * MIB))
    assert huge.status_code == 413
    assert huge.json()["error"]["code"] == "request_too_large"
    json_body = alice.post(
        "/api/mutations",
        content=b'{"x": "' + b"a" * (MIB + 10) + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert json_body.status_code == 413
    assert json_body.json()["error"]["code"] == "request_too_large"
    build = alice.post(
        "/api/containers/build",
        data={"signature": "none"},
        files={"files": ("big.bin", b"\0" * (4 * MIB + 10), "application/octet-stream")},
    )
    assert build.status_code == 413


def test_signed_upload_urls_expire(alice: Browser, clock: Clock, cms_bytes: bytes) -> None:
    ticket = _start(alice, "x.aff4l", len(cms_bytes))
    clock.offset = dt.timedelta(minutes=16)
    response = alice.send_to_signed_url(ticket, cms_bytes)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "signed_url_invalid"
    assert _complete(alice, ticket).status_code == 404


def test_open_uploads_are_capped(alice: Browser, monkeypatch: pytest.MonkeyPatch) -> None:
    from coverage_api.context import ApiContext
    from coverage_db.quotas import QuotaLimits

    context: ApiContext = alice.client.app.state.context  # type: ignore[attr-defined]
    monkeypatch.setattr(context, "quotas", QuotaLimits(storage_bytes=1024 * MIB))
    for _ in range(10):
        _start(alice, "x.zip", 10)
    response = alice.post("/api/containers/uploads", json={"file_name": "x.zip", "size": 10})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "too_many_uploads"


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
    data = alice.download(f"/api/containers/{body['id']}/download")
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


def test_builder_evidence_files_are_limited_to_3_mb(alice: Browser) -> None:
    response = alice.post(
        "/api/containers/build",
        data={"signature": "none"},
        files=[
            ("files", ("a.bin", b"\0" * (2 * MIB), "application/octet-stream")),
            ("files", ("b.bin", b"\0" * (MIB + 10), "application/octet-stream")),
        ],
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "upload_too_large"
    assert "3.0 MB" in response.json()["error"]["message"]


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
    keys = _stored(store)
    assert keys
    for key in keys:
        content = store.get(key, max_bytes=30 * MIB)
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


def test_containers_list_by_origin_and_delete(
    alice: Browser, cms_bytes: bytes, store: LocalObjectStore
) -> None:
    uploaded = alice.upload(cms_bytes)
    alice.post("/api/containers/build", data={"signature": "none"})
    assert alice.get("/api/containers").json()["total"] == 2
    assert alice.get("/api/containers", params={"origin": "built"}).json()["total"] == 1
    assert len(_stored(store)) == 2
    assert alice.delete(f"/api/containers/{uploaded['id']}").status_code == 204
    assert alice.get(f"/api/containers/{uploaded['id']}").status_code == 404
    assert alice.delete(f"/api/containers/{uploaded['id']}").status_code == 404
    assert len(_stored(store)) == 1  # the object is removed after the commit


def _quota(alice: Browser, monkeypatch: pytest.MonkeyPatch, storage_bytes: int) -> None:
    from coverage_api.context import ApiContext
    from coverage_db.quotas import QuotaLimits

    context: ApiContext = alice.client.app.state.context  # type: ignore[attr-defined]
    monkeypatch.setattr(context, "quotas", QuotaLimits(storage_bytes=storage_bytes))


def test_storage_quota_is_reported_in_plain_words(
    alice: Browser, cms_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    _quota(alice, monkeypatch, 25 * MIB + len(cms_bytes) // 2)
    alice.upload(cms_bytes)
    response = alice.post(
        "/api/containers/uploads", json={"file_name": "x.aff4l", "size": len(cms_bytes)}
    )
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "quota_exceeded"
    assert error["details"]["kind"] == "storage"
    assert error["message"].startswith("Storage quota reached")
    usage = alice.get("/api/account").json()["usage"]
    assert usage["storage_bytes"] == len(cms_bytes)
    assert usage["storage_reserved_bytes"] == 25 * MIB  # the first URL is still valid


def test_an_open_upload_url_reserves_its_size_until_it_expires(
    alice: Browser,
    anonymous: Browser,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from coverage_api.testing import INTERNAL_SECRET

    _quota(alice, monkeypatch, 25 * MIB + 1000)
    ticket = _start(alice, "x.zip", 10)  # announced small; the URL accepts 25 MB
    assert ticket["max_bytes"] == 25 * MIB
    refused = alice.post("/api/containers/build", data={"signature": "none"})
    assert refused.status_code == 409  # nothing else fits while the URL may store 25 MB
    assert refused.json()["error"]["code"] == "quota_exceeded"
    clock.offset = dt.timedelta(minutes=16)
    report = anonymous.client.post(
        "/api/internal/maintenance", headers={"X-Coverage-Internal-Secret": INTERNAL_SECRET}
    ).json()
    assert report["expired_uploads"] == 1
    assert alice.get("/api/account").json()["usage"]["storage_reserved_bytes"] == 0
    assert alice.post("/api/containers/build", data={"signature": "none"}).status_code == 201


def test_a_completed_upload_cannot_be_replaced_through_its_still_valid_url(
    alice: Browser, cms_bytes: bytes, raw_bytes: bytes, store: LocalObjectStore
) -> None:
    ticket = _start(alice, "x.aff4l", len(cms_bytes))
    assert alice.send_to_signed_url(ticket, cms_bytes).status_code == 204
    container = _complete(alice, ticket).json()
    again = alice.send_to_signed_url(ticket, raw_bytes)  # the URL has not expired yet
    assert again.status_code == 204
    assert alice.download(f"/api/containers/{container['id']}/download") == cms_bytes
    assert _complete(alice, ticket).status_code == 404  # and it cannot be completed again
    usage = alice.get("/api/account").json()["usage"]
    assert usage["storage_reserved_bytes"] == 25 * MIB  # held until the URL expires


def test_the_ticket_reports_the_real_expiry_of_its_url(alice: Browser, clock: Clock) -> None:
    ticket = _start(alice, "x.zip", 10)
    expires = dt.datetime.fromisoformat(str(ticket["expires_at"]))
    now = dt.datetime.now(dt.UTC)
    assert now + dt.timedelta(minutes=14) < expires <= now + dt.timedelta(minutes=15, seconds=2)

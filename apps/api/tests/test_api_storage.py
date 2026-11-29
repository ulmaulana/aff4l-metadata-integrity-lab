"""Object storage backends: Supabase Storage over REST, and the api on that backend.

The Supabase side is an in-memory stand-in behind an httpx mock transport that
answers the Storage API requests the backend makes; it is a test double, not
a recording of Supabase.
"""

import dataclasses
import datetime as dt
import json
import re
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from coverage_api.app import create_app
from coverage_api.context import ApiContext, create_store
from coverage_api.supabase_storage import SupabaseObjectStore
from coverage_api.testing import ORIGIN, Browser
from coverage_db.settings import ApiSettings, StorageBackend
from coverage_db.storage import (
    FileKind,
    LocalObjectStore,
    ObjectMissing,
    ObjectTooLarge,
    StorageError,
    ledger_key,
    new_key,
    unit_of_work,
)

PROJECT = "https://project.supabase.test"
SERVICE_KEY = "fixture-service-key"  # a test value, not a credential
BUCKET = "containers"


class FakeSupabaseStorage:
    """Answers the Storage REST requests SupabaseObjectStore sends, from a dict."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.updated: dict[str, str] = {}
        self.requests: list[httpx.Request] = []
        self.fail_with: int | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["authorization"] == f"Bearer {SERVICE_KEY}"
        assert request.headers["apikey"] == SERVICE_KEY
        if self.fail_with is not None:
            return httpx.Response(self.fail_with, json={"error": "fixture failure"})
        path = unquote(request.url.path)
        prefix = "/storage/v1/object/"
        assert path.startswith(prefix), path
        rest = path[len(prefix) :]
        if request.method == "POST" and rest.startswith(f"upload/sign/{BUCKET}/"):
            key = rest[len(f"upload/sign/{BUCKET}/") :]
            return httpx.Response(
                200, json={"url": f"/object/upload/sign/{BUCKET}/{key}?token=upload-token"}
            )
        if request.method == "POST" and rest.startswith(f"sign/{BUCKET}/"):
            key = rest[len(f"sign/{BUCKET}/") :]
            seconds = json.loads(request.content)["expiresIn"]
            return httpx.Response(
                200, json={"signedURL": f"/object/sign/{BUCKET}/{key}?token=t{seconds}"}
            )
        if request.method == "POST" and rest == f"list/{BUCKET}":
            return httpx.Response(200, json=self._list(json.loads(request.content)))
        if request.method == "POST" and rest == "copy":
            body = json.loads(request.content)
            assert body["bucketId"] == BUCKET
            if body["sourceKey"] not in self.objects:
                return httpx.Response(
                    400,
                    json={"statusCode": "404", "error": "not_found", "message": "Object not found"},
                )
            self.objects[body["destinationKey"]] = self.objects[body["sourceKey"]]
            self.updated[body["destinationKey"]] = self.updated[body["sourceKey"]]
            return httpx.Response(200, json={"Key": f"{BUCKET}/{body['destinationKey']}"})
        if request.method == "DELETE" and rest == BUCKET:
            removed = []
            for key in json.loads(request.content)["prefixes"]:
                if self.objects.pop(key, None) is not None:
                    removed.append({"name": key})
            return httpx.Response(200, json=removed)
        key = rest[len(f"{BUCKET}/") :]
        if request.method == "POST":
            if key in self.objects:
                return httpx.Response(400, json={"error": "Duplicate", "message": "exists"})
            self.objects[key] = (request.content, request.headers["content-type"])
            self.updated[key] = "2026-11-20T10:00:00.000Z"
            return httpx.Response(200, json={"Key": f"{BUCKET}/{key}"})
        if request.method == "GET":
            if key not in self.objects:
                return httpx.Response(
                    400,
                    json={"statusCode": "404", "error": "not_found", "message": "Object not found"},
                )
            return httpx.Response(200, content=self.objects[key][0])
        raise AssertionError(f"unexpected request {request.method} {path}")

    def _list(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        prefix = str(body["prefix"])
        offset, limit = int(body["offset"]), int(body["limit"])
        entries: list[dict[str, Any]] = []
        if prefix == "":
            folders = sorted({key.split("/", 1)[0] for key in self.objects})
            entries = [{"name": name, "id": None} for name in folders]
        else:
            for key in sorted(self.objects):
                folder, _, name = key.partition("/")
                if folder == prefix:
                    entries.append(
                        {"name": name, "id": "id-" + name, "updated_at": self.updated[key]}
                    )
        return entries[offset : offset + limit]


@pytest.fixture
def fake() -> FakeSupabaseStorage:
    return FakeSupabaseStorage()


@pytest.fixture
def supabase(fake: FakeSupabaseStorage) -> SupabaseObjectStore:
    return SupabaseObjectStore(
        PROJECT + "/", SERVICE_KEY, BUCKET, transport=httpx.MockTransport(fake.handle)
    )


def test_objects_are_stored_read_and_deleted_through_the_rest_api(
    supabase: SupabaseObjectStore, fake: FakeSupabaseStorage
) -> None:
    key = new_key(7, FileKind.CONTAINER)
    supabase.put(key, b"PK fixture", "application/zip")
    assert fake.objects[key] == (b"PK fixture", "application/zip")
    assert fake.requests[-1].headers["x-upsert"] == "false"
    assert supabase.get(key, max_bytes=100) == b"PK fixture"
    with pytest.raises(ObjectTooLarge):
        supabase.get(key, max_bytes=3)
    with pytest.raises(StorageError):
        supabase.put(key, b"again", "application/zip")  # never overwritten
    supabase.delete([key])
    assert fake.objects == {}
    with pytest.raises(ObjectMissing):
        supabase.get(key, max_bytes=100)
    supabase.delete([])  # nothing to send
    assert fake.requests[-1].method == "GET"


def test_keys_are_checked_before_any_request(supabase: SupabaseObjectStore) -> None:
    for key in ("../7/x.aff4l", "7/../../etc", "7/x.exe", ""):
        with pytest.raises(StorageError):
            supabase.put(key, b"x", "application/zip")


def test_signed_upload_and_download_urls(supabase: SupabaseObjectStore) -> None:
    key = new_key(7, FileKind.CONTAINER)
    before = dt.datetime.now(dt.UTC)
    upload = supabase.signed_upload(
        key, content_type="application/zip", max_bytes=10, expires_in=dt.timedelta(minutes=15)
    )
    assert upload.method == "PUT"
    assert upload.url == (
        f"{PROJECT}/storage/v1/object/upload/sign/{BUCKET}/{key}?token=upload-token"
    )
    assert upload.headers == {"Content-Type": "application/zip", "x-upsert": "false"}
    # Supabase fixes the lifetime of a signed upload URL at two hours, whatever is asked:
    # that real expiry is reported, so the upload stays reserved for as long as it is usable.
    for expiry in (
        upload,
        supabase.signed_upload(
            key, content_type="application/zip", max_bytes=10, expires_in=dt.timedelta(hours=9)
        ),
    ):
        assert (
            before + dt.timedelta(hours=2, seconds=-2)
            <= expiry.expires_at
            <= before + dt.timedelta(hours=2, seconds=2)
        )
    download = supabase.signed_download(
        key,
        filename="container-1-abc.aff4l",
        content_type="application/zip",
        expires_in=dt.timedelta(minutes=5),
    )
    parts = urlsplit(download.url)
    assert f"{parts.scheme}://{parts.netloc}" == PROJECT
    assert parts.path == f"/storage/v1/object/sign/{BUCKET}/{key}"
    assert parse_qs(parts.query) == {"token": ["t300"], "download": ["container-1-abc.aff4l"]}
    assert download.method == "GET"


def test_listing_walks_owner_folders_and_the_ledger(
    supabase: SupabaseObjectStore, fake: FakeSupabaseStorage
) -> None:
    keys = [new_key(7, FileKind.CONTAINER), new_key(8, FileKind.ATTACHMENT)]
    for key in keys:
        supabase.put(key, b"x", "application/octet-stream")
    entry = ledger_key("a" * 64)
    supabase.put(entry, b"{}", "application/json")
    fake.objects["7/not-a-lab-object.txt"] = (b"x", "text/plain")
    fake.updated["7/not-a-lab-object.txt"] = "2026-11-20T10:00:00Z"
    listed = list(supabase.list_objects())
    assert sorted(item.key for item in listed) == sorted(keys)
    assert all(item.modified_at == dt.datetime(2026, 11, 20, 10, tzinfo=dt.UTC) for item in listed)
    assert [item.key for item in supabase.list_ledger()] == [entry]


def test_objects_are_copied_server_side_to_a_fresh_key(
    supabase: SupabaseObjectStore, fake: FakeSupabaseStorage
) -> None:
    source, target = new_key(7, FileKind.CONTAINER), new_key(7, FileKind.CONTAINER)
    with pytest.raises(ObjectMissing):
        supabase.copy(source, target)
    supabase.put(source, b"PK uploaded", "application/zip")
    supabase.copy(source, target)
    assert fake.objects[target][0] == b"PK uploaded"
    assert fake.requests[-1].url.path == "/storage/v1/object/copy"
    with pytest.raises(StorageError):
        supabase.copy(source, "../escape")


def refuse_connections(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def test_transport_failures_are_storage_errors() -> None:
    """The review's script: a network error from Supabase must not escape as httpx's own."""
    down = SupabaseObjectStore(
        PROJECT, SERVICE_KEY, BUCKET, transport=httpx.MockTransport(refuse_connections)
    )
    key = new_key(7, FileKind.CONTAINER)
    calls: list[Callable[[], object]] = [
        lambda: down.put(key, b"x", "application/zip"),
        lambda: down.get(key, max_bytes=10),
        lambda: down.delete([key]),
        lambda: down.copy(key, new_key(7, FileKind.CONTAINER)),
        lambda: down.signed_upload(
            key, content_type="application/zip", max_bytes=1, expires_in=dt.timedelta(minutes=1)
        ),
        lambda: down.signed_download(
            key, filename="x", content_type="application/zip", expires_in=dt.timedelta(minutes=1)
        ),
        lambda: list(down.list_objects()),
        lambda: list(down.list_ledger()),
    ]
    for call in calls:
        with pytest.raises(StorageError) as raised:
            call()
        assert "ConnectError" in str(raised.value)
        assert "refused" not in str(raised.value)


class _Session:
    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def test_a_failed_removal_after_a_commit_does_not_fail_the_request() -> None:
    down = SupabaseObjectStore(
        PROJECT, SERVICE_KEY, BUCKET, transport=httpx.MockTransport(refuse_connections)
    )
    with unit_of_work(_Session(), down) as files:  # type: ignore[arg-type]
        files.remove_after_commit([new_key(7, FileKind.CONTAINER)])  # left for the orphan sweep


def test_storage_errors_are_reported_without_response_bodies(
    supabase: SupabaseObjectStore, fake: FakeSupabaseStorage
) -> None:
    fake.fail_with = 500
    with pytest.raises(StorageError) as raised:
        supabase.signed_download(
            new_key(7, FileKind.CONTAINER),
            filename="x.aff4l",
            content_type="application/zip",
            expires_in=dt.timedelta(minutes=5),
        )
    assert "500" in str(raised.value)
    assert "fixture failure" not in str(raised.value)


def test_settings_select_the_backend(tmp_path: Any) -> None:
    local = ApiSettings(  # type: ignore[call-arg]  # _env_file: a pydantic-settings option
        _env_file=None,
        database_url="postgresql+psycopg://u@127.0.0.1:5432/x",
        public_url=ORIGIN,
        storage_dir=tmp_path,
    )
    assert isinstance(create_store(local), LocalObjectStore)
    remote = ApiSettings(  # type: ignore[call-arg]  # _env_file: a pydantic-settings option
        _env_file=None,
        database_url="postgresql+psycopg://u@127.0.0.1:5432/x",
        public_url=ORIGIN,
        storage_backend=StorageBackend.SUPABASE,
        supabase_url=PROJECT,
        supabase_service_key=SecretStr(SERVICE_KEY),
    )
    store = create_store(remote)
    assert isinstance(store, SupabaseObjectStore)
    assert store.bucket == "containers"


@pytest.fixture
def supabase_browser(
    context: ApiContext, supabase: SupabaseObjectStore
) -> Iterator[Callable[[], Browser]]:
    app = create_app(dataclasses.replace(context, store=supabase))
    clients: list[TestClient] = []

    def make() -> Browser:
        client = TestClient(app, base_url=ORIGIN)
        client.__enter__()
        clients.append(client)
        return Browser(client)

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.mark.postgres
def test_the_api_hands_out_supabase_urls_and_reads_uploads_from_the_bucket(
    supabase_browser: Callable[[], Browser],
    fake: FakeSupabaseStorage,
    cms_bytes: bytes,
) -> None:
    browser = supabase_browser()
    assert browser.register("alice", display_name="Alice Fixture").status_code == 201
    ticket = browser.post(
        "/api/containers/uploads", json={"file_name": "x.aff4l", "size": len(cms_bytes)}
    ).json()
    upload = urlsplit(ticket["upload_url"])
    assert f"{upload.scheme}://{upload.netloc}" == PROJECT
    match = re.fullmatch(rf"/storage/v1/object/upload/sign/{BUCKET}/(.+)", upload.path)
    assert match is not None
    key = unquote(match[1])
    assert re.fullmatch(r"[0-9]+/[0-9a-f]{32}\.aff4l", key)  # opaque: no file name
    assert ticket["headers"]["x-upsert"] == "false"
    fake.objects[key] = (cms_bytes, "application/zip")  # what the browser's PUT does
    fake.updated[key] = "2026-11-20T10:00:00Z"
    expires = dt.datetime.fromisoformat(ticket["expires_at"])
    assert expires > dt.datetime.now(dt.UTC) + dt.timedelta(hours=1, minutes=59)  # the real expiry
    completed = browser.post(f"/api/containers/uploads/{ticket['upload_id']}/complete")
    assert completed.status_code == 201, completed.text
    container = completed.json()
    assert key not in fake.objects  # the upload key is deleted; the copy is what is kept
    (kept,) = fake.objects
    assert kept != key
    assert fake.objects[kept][0] == cms_bytes
    download = browser.get(f"/api/containers/{container['id']}/download").json()
    assert download["url"].startswith(f"{PROJECT}/storage/v1/object/sign/{BUCKET}/{kept}")
    assert "download=container-" in download["url"]
    local = browser.get("/api/storage/local/" + "t" * 40)
    assert local.status_code == 404  # the local endpoints exist only for the local backend
    put = browser.put("/api/storage/local/" + "t" * 40, content=b"x")
    assert put.status_code == 404


@pytest.mark.postgres
def test_a_refused_upload_is_deleted_from_the_bucket(
    supabase_browser: Callable[[], Browser], fake: FakeSupabaseStorage
) -> None:
    browser = supabase_browser()
    assert browser.register("alice").status_code == 201
    ticket = browser.post("/api/containers/uploads", json={"file_name": "x.zip", "size": 9}).json()
    key = unquote(urlsplit(ticket["upload_url"]).path.split(f"/{BUCKET}/", 1)[1])
    fake.objects[key] = (b"not a zip", "application/zip")
    fake.updated[key] = "2026-11-20T10:00:00Z"
    refused = browser.post(f"/api/containers/uploads/{ticket['upload_id']}/complete")
    assert refused.status_code == 422
    assert fake.objects == {}


@pytest.mark.postgres
def test_local_signed_urls_are_bound_to_one_object_and_operation(
    alice: Browser, anonymous: Browser, store: LocalObjectStore, cms_bytes: bytes
) -> None:
    ticket = alice.post(
        "/api/containers/uploads", json={"file_name": "x.aff4l", "size": len(cms_bytes)}
    ).json()
    url = ticket["upload_url"]
    token = url.rsplit("/", 1)[1]
    body, _, mac = token.partition(".")
    tampered = f"/api/storage/local/{body[:-2]}AA.{mac}"
    assert anonymous.put(tampered, content=cms_bytes).status_code == 403
    assert anonymous.get(url).status_code == 403  # an upload token cannot read
    assert anonymous.put(url, content=cms_bytes).status_code == 204  # the URL is the grant
    other = LocalObjectStore(store.root)  # another process: another signing key
    foreign = other.signed_upload(
        new_key(1, FileKind.CONTAINER),
        content_type="application/zip",
        max_bytes=10,
        expires_in=dt.timedelta(minutes=5),
    )
    assert anonymous.put(foreign.url, content=b"x").status_code == 403

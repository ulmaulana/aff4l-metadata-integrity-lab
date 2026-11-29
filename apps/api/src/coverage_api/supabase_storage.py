"""Supabase Storage backend of coverage_db.storage.ObjectStore (docs/adr/0005-hosting.md).

Talks to the Storage REST API of one private bucket with httpx; no Supabase SDK.
Only the api holds the service key. The browser receives:

- for uploads, a signed upload URL (`POST /object/upload/sign/{bucket}/{key}`),
  to which it sends one `PUT` with the file; Supabase fixes its lifetime at two
  hours (so that is the expiry reported and recorded), and the bucket's own
  file size limit (set to 25 MB at deployment) is the hard limit, checked
  again by the api when the upload is completed. On completion the object is
  copied server side (`POST /object/copy`) to a fresh key before it is read;
- for downloads, a signed URL (`POST /object/sign/{bucket}/{key}`) valid for
  the requested seconds, with `download=<file name>` so the browser saves it.

The endpoint shapes follow the Storage API as used by supabase/storage-js;
they could not be exercised against a real project from the development
machine and are covered by tests with an httpx mock transport. Every
transport failure (connection, timeout, protocol) is raised as StorageError,
like an error answer, so callers handle both the same way.
"""

import datetime as dt
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Final
from urllib.parse import quote, urlencode

import httpx

from coverage_db.storage import (
    LEDGER_PREFIX,
    ObjectMissing,
    ObjectTooLarge,
    SignedRequest,
    StorageError,
    StoredObject,
    check_key,
)

TIMEOUT: Final = httpx.Timeout(30.0, connect=10.0)
SIGNED_UPLOAD_LIFETIME: Final = dt.timedelta(hours=2)
LIST_PAGE: Final = 1000


class SupabaseObjectStore:
    def __init__(
        self,
        project_url: str,
        service_key: str,
        bucket: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base = f"{project_url.rstrip('/')}/storage/v1"
        self.bucket = bucket
        self._service_key = service_key
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=TIMEOUT,
            transport=self._transport,
            headers={
                "Authorization": f"Bearer {self._service_key}",
                "apikey": self._service_key,
            },
        )

    def _object_path(self, key: str) -> str:
        return f"{quote(self.bucket)}/{quote(check_key(key))}"

    @staticmethod
    def _fail(step: str, response: httpx.Response) -> StorageError:
        if response.status_code in {400, 404} and "not found" in response.text.lower():
            return ObjectMissing(f"{step}: the object does not exist")
        return StorageError(f"{step}: Supabase Storage answered {response.status_code}")

    @staticmethod
    @contextmanager
    def _guard(step: str) -> Iterator[None]:
        """Raise a transport failure of httpx as StorageError naming the step."""
        try:
            yield
        except httpx.HTTPError as error:
            raise StorageError(f"{step}: {type(error).__name__}") from error

    def put(self, key: str, data: bytes, content_type: str) -> None:
        step = "storing an object"
        with self._guard(step), self._client() as client:
            response = client.post(
                f"{self.base}/object/{self._object_path(key)}",
                content=data,
                headers={"Content-Type": content_type, "x-upsert": "false"},
            )
        if response.status_code not in {200, 201}:
            raise self._fail(step, response)

    def get(self, key: str, max_bytes: int) -> bytes:
        step = "reading an object"
        received = bytearray()
        with (
            self._guard(step),
            self._client() as client,
            client.stream("GET", f"{self.base}/object/{self._object_path(key)}") as response,
        ):
            if response.status_code != 200:
                response.read()
                raise self._fail(step, response)
            for chunk in response.iter_bytes():
                received.extend(chunk)
                if len(received) > max_bytes:
                    raise ObjectTooLarge("the object is larger than allowed")
        return bytes(received)

    def delete(self, keys: Sequence[str]) -> None:
        if not keys:
            return
        step = "deleting objects"
        prefixes = [check_key(key) for key in keys]
        with self._guard(step), self._client() as client:
            for start in range(0, len(prefixes), LIST_PAGE):
                response = client.request(
                    "DELETE",
                    f"{self.base}/object/{quote(self.bucket)}",
                    json={"prefixes": prefixes[start : start + LIST_PAGE]},
                )
                if response.status_code not in {200, 204}:
                    raise self._fail(step, response)

    def copy(self, source: str, target: str) -> None:
        step = "copying an object"
        body = {
            "bucketId": self.bucket,
            "sourceKey": check_key(source),
            "destinationKey": check_key(target),
        }
        with self._guard(step), self._client() as client:
            response = client.post(f"{self.base}/object/copy", json=body)
        if response.status_code not in {200, 201}:
            raise self._fail(step, response)

    def signed_upload(
        self, key: str, *, content_type: str, max_bytes: int, expires_in: dt.timedelta
    ) -> SignedRequest:
        """A signed upload URL. Its lifetime is Supabase's fixed two hours, whatever
        `expires_in` asks for, and that real expiry is what is returned."""
        step = "signing an upload"
        with self._guard(step), self._client() as client:
            response = client.post(f"{self.base}/object/upload/sign/{self._object_path(key)}")
            if response.status_code == 200:
                relative = _string(response.json(), "url")
        if response.status_code != 200:
            raise self._fail(step, response)
        expires_at = dt.datetime.now(dt.UTC) + SIGNED_UPLOAD_LIFETIME
        return SignedRequest(
            url=f"{self.base}{relative}",
            method="PUT",
            headers={"Content-Type": content_type, "x-upsert": "false"},
            expires_at=expires_at.replace(microsecond=0),
        )

    def signed_download(
        self, key: str, *, filename: str, content_type: str, expires_in: dt.timedelta
    ) -> SignedRequest:
        step = "signing a download"
        seconds = max(1, int(expires_in.total_seconds()))
        with self._guard(step), self._client() as client:
            response = client.post(
                f"{self.base}/object/sign/{self._object_path(key)}", json={"expiresIn": seconds}
            )
            if response.status_code == 200:
                relative = _string(response.json(), "signedURL")
        if response.status_code != 200:
            raise self._fail(step, response)
        separator = "&" if "?" in relative else "?"
        url = f"{self.base}{relative}{separator}{urlencode({'download': filename})}"
        expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=seconds)
        return SignedRequest(url, "GET", {}, expires_at.replace(microsecond=0))

    def list_objects(self) -> Iterator[StoredObject]:
        with self._guard("listing objects"), self._client() as client:
            for folder in self._list(client, ""):
                if folder.get("id") is not None or not str(folder.get("name", "")).isdigit():
                    continue
                for entry in self._list(client, str(folder["name"])):
                    if entry.get("id") is None:
                        continue
                    key = f"{folder['name']}/{entry['name']}"
                    try:
                        check_key(key)
                    except StorageError:
                        continue
                    yield StoredObject(key, _timestamp(entry))

    def list_ledger(self) -> Iterator[StoredObject]:
        with self._guard("listing objects"), self._client() as client:
            for entry in self._list(client, LEDGER_PREFIX):
                if entry.get("id") is None:
                    continue
                key = f"{LEDGER_PREFIX}/{entry['name']}"
                try:
                    check_key(key)
                except StorageError:
                    continue
                yield StoredObject(key, _timestamp(entry))

    def _list(self, client: httpx.Client, prefix: str) -> Iterator[dict[str, Any]]:
        offset = 0
        while True:
            response = client.post(
                f"{self.base}/object/list/{quote(self.bucket)}",
                json={"prefix": prefix, "limit": LIST_PAGE, "offset": offset},
            )
            if response.status_code != 200:
                raise self._fail("listing objects", response)
            page = response.json()
            if not isinstance(page, list):
                raise StorageError("listing objects: unexpected answer from Supabase Storage")
            yield from (entry for entry in page if isinstance(entry, dict))
            if len(page) < LIST_PAGE:
                return
            offset += LIST_PAGE


def _string(body: object, field: str) -> str:
    if isinstance(body, dict) and isinstance(body.get(field), str):
        return str(body[field])
    raise StorageError(f"unexpected answer from Supabase Storage (no {field})")


def _timestamp(entry: dict[str, Any]) -> dt.datetime:
    for field in ("updated_at", "created_at"):
        value = entry.get(field)
        if isinstance(value, str):
            try:
                parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)
    return dt.datetime.now(dt.UTC)  # unknown age: treated as new, so never swept

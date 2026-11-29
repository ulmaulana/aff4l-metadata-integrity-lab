# ruff: noqa: ANN401  # Browser passes TestClient keyword arguments through unchanged
"""Test support for the API suites; the application never imports this module.

- `Browser`: a TestClient with its own cookie jar that sends the Origin and
  CSRF headers a browser on the site would send, and registers or signs in
  the way the web app does (`GET /api/me` first, for the CSRF cookie).
- `fixture_container`: containers from the reference builder, labeled as fixtures.
- `PASSWORD`: the password of every fixture account (a fixture, not a secret).
"""

import datetime as dt
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from coverage_api.context import ApiContext
from coverage_api.processing import run_batch
from coverage_core.builder import BuildOptions, SignatureOptions, build_container, sample_files
from coverage_core.pki import KeyType
from coverage_core.spec import SignatureForm
from coverage_db.settings import ApiSettings, StorageBackend

ORIGIN = "https://lab.test"
"""The one origin of the web and the api in tests (COVERAGE_PUBLIC_URL)."""
ADMIN_USERNAME = "operator"
PASSWORD = "fixture password 1"  # noqa: S105  # a test fixture, not a secret
INTERNAL_SECRET = "fixture-internal-secret"  # noqa: S105  # a test fixture, not a secret
FIXTURE_CREATED = dt.datetime(2026, 11, 20, 8, 0, 0, tzinfo=dt.UTC)


def fixture_container(form: SignatureForm | None, *, seed: str, secondary: bool = True) -> bytes:
    """A fixture container from the reference builder (ECDSA keys keep it fast)."""
    signature = None if form is None else SignatureOptions(form, key_type=KeyType.ECDSA_P256)
    return build_container(
        BuildOptions(
            files=sample_files(),
            secondary=secondary,
            signature=signature,
            created=FIXTURE_CREATED,
            seed=seed,
        )
    ).data


class Browser:
    """A TestClient with its own cookie jar that sends Origin and the CSRF header."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    @property
    def csrf(self) -> str:
        return self.client.cookies.get("coverage_csrf") or ""

    def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        headers = {"Origin": ORIGIN, "X-CSRF-Token": self.csrf}
        headers.update(extra or {})
        return headers

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        response: httpx.Response = self.client.get(url, **kwargs)
        return response

    def post(
        self, url: str, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        response: httpx.Response = self.client.post(url, headers=self._headers(headers), **kwargs)
        return response

    def delete(
        self, url: str, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        response: httpx.Response = self.client.delete(url, headers=self._headers(headers), **kwargs)
        return response

    def put(self, url: str, headers: dict[str, str] | None = None, **kwargs: Any) -> httpx.Response:
        response: httpx.Response = self.client.put(url, headers=self._headers(headers), **kwargs)
        return response

    def send_to_signed_url(self, ticket: dict[str, Any], data: bytes) -> httpx.Response:
        """What the browser does with an upload ticket: one PUT to its URL."""
        url = str(ticket["upload_url"])
        if not url.startswith("/api/"):
            raise AssertionError("the local backend must hand out relative /api/ URLs")
        return self.put(url, content=data, headers=dict(ticket["headers"]))

    def upload(self, data: bytes, name: str = "fixture.aff4l") -> dict[str, Any]:
        """The browser's whole container upload: ticket, PUT to storage, complete."""
        started = self.post("/api/containers/uploads", json={"file_name": name, "size": len(data)})
        if started.status_code != 201:
            raise AssertionError(f"upload failed: {started.status_code} {started.text}")
        ticket: dict[str, Any] = started.json()
        sent = self.send_to_signed_url(ticket, data)
        if sent.status_code != 204:
            raise AssertionError(f"upload failed: {sent.status_code} {sent.text}")
        completed = self.post(f"/api/containers/uploads/{ticket['upload_id']}/complete")
        if completed.status_code != 201:
            raise AssertionError(f"upload failed: {completed.status_code} {completed.text}")
        body: dict[str, Any] = completed.json()
        return body

    def download(self, ticket_url: str, headers: dict[str, str] | None = None) -> bytes:
        """Follow a download ticket from a /download route to the file's bytes."""
        ticket = self.get(ticket_url, headers=headers)
        if ticket.status_code != 200:
            raise AssertionError(f"download failed: {ticket.status_code} {ticket.text}")
        file = self.get(str(ticket.json()["url"]))
        if file.status_code != 200:
            raise AssertionError(f"download failed: {file.status_code} {file.text}")
        return bytes(file.content)

    def ensure_csrf_cookie(self) -> None:
        """What the web app does first: `GET /api/me` sets the CSRF cookie when missing."""
        if not self.csrf:
            self.get("/api/me")

    def register(
        self, username: str, password: str = PASSWORD, *, display_name: str | None = None
    ) -> httpx.Response:
        """The registration form: creates the account and signs this browser in."""
        self.ensure_csrf_cookie()
        body: dict[str, Any] = {"username": username, "password": password}
        if display_name is not None:
            body["display_name"] = display_name
        return self.post("/api/auth/register", json=body)

    def sign_in(self, username: str, password: str = PASSWORD) -> httpx.Response:
        """The sign-in form."""
        self.ensure_csrf_cookie()
        return self.post("/api/auth/login", json={"username": username, "password": password})


class Clock:
    def __init__(self) -> None:
        self.offset = dt.timedelta(0)

    def __call__(self) -> dt.datetime:
        return dt.datetime.now(dt.UTC) + self.offset


def make_settings(database_url: str, schema: str, storage_dir: Path) -> ApiSettings:
    """API settings for tests: one origin and local storage.

    A `.env` file in the working directory is never read: tests must not pick up
    a developer's real database or storage settings.
    """
    return ApiSettings(  # type: ignore[call-arg]  # _env_file is a pydantic-settings init option
        _env_file=None,
        database_url=database_url,
        database_schema=schema,
        public_url=ORIGIN,
        storage_backend=StorageBackend.LOCAL,
        storage_dir=storage_dir,
        internal_secret=SecretStr(INTERNAL_SECRET),
    )


def drain_queue(context: ApiContext) -> int:
    """Process queued runs the way pg_cron does, until none is left; returns how many ran."""
    executed = 0
    while True:
        report = run_batch(context, budget_seconds=60)
        executed += report.executed
        if report.queued_remaining == 0 or report.executed == 0:
            return executed

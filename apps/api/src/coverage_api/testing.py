# ruff: noqa: ANN401  # Browser passes TestClient keyword arguments through unchanged
"""Test support for the API suites; the application never imports this module.

- `FakeProviders`: GitHub's and Google's OAuth endpoints answered in memory
  through an httpx mock transport, checking PKCE and signing Google ID tokens
  with a fixture key, so no test touches the network.
- `Browser`: a TestClient with its own cookie jar that sends the Origin and
  CSRF headers a browser on the site would send.
- `FixtureManualAdapter`: a manual verifier with a fixture capability table.
- `fixture_container`: containers from the reference builder, labeled as fixtures.
"""

import base64
import datetime as dt
import hashlib
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from coverage_api.oauth import (
    GITHUB_EMAILS_URL,
    GITHUB_TOKEN_URL,
    GITHUB_USER_URL,
    GOOGLE_JWKS_URL,
    GOOGLE_TOKEN_URL,
)
from coverage_core.adapters import registry
from coverage_core.adapters.base import ManualAdapter, VerifierAdapter
from coverage_core.builder import BuildOptions, SignatureOptions, build_container, sample_files
from coverage_core.capability import AdapterMode, CapabilityTable, Protection
from coverage_core.limits import DEFAULT_LIMITS
from coverage_core.pki import KeyType
from coverage_core.results import Support
from coverage_core.runs import execute_run
from coverage_core.spec import SignatureForm
from coverage_db.enums import RunStatus
from coverage_db.models import Run
from coverage_db.queue import RunDeferrer
from coverage_db.runs import ClaimStatus, claim_run, finish_run
from coverage_db.settings import ApiSettings
from coverage_db.storage import ObjectStore

PUBLIC_URL = "https://lab.test"
INTERNAL_SECRET = "fixture-internal-secret"  # noqa: S105  # test fixture only
ADMIN_SUBJECT = "9000"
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


class FixtureManualAdapter(ManualAdapter):
    """A manual verifier used only by tests; its capability table is a fixture."""

    key = "fixture-manual"
    display_name = "Fixture manual verifier"
    version = "0.0.1"

    @property
    def capabilities(self) -> CapabilityTable:
        return CapabilityTable(
            verifier=self.key,
            display_name=self.display_name,
            version=self.version,
            mode=AdapterMode.MANUAL,
            confirmed=False,
            source="test fixture",
            protections=dict.fromkeys(Protection, Support.SUPPORTED),
        )


def fixture_adapters() -> dict[str, VerifierAdapter]:
    """The real adapters plus the fixture manual verifier."""
    return {**registry(), FixtureManualAdapter.key: FixtureManualAdapter()}


@dataclass
class PendingSignIn:
    subject: str
    name: str | None
    email: str | None
    challenge: str
    nonce: str | None
    claims: dict[str, Any] = field(default_factory=dict)


class FakeProviders:
    """GitHub's and Google's endpoints, answered in memory for the OAuth tests."""

    def __init__(self) -> None:
        self.pending: dict[str, PendingSignIn] = {}
        self.tokens: dict[str, PendingSignIn] = {}
        self.key = RSAKey.generate_key(2048, parameters={"kid": "fixture-key"})
        self.client_id = "google-fixture-client"
        self.requests: list[str] = []

    def register(self, pending: PendingSignIn) -> str:
        code = secrets.token_urlsafe(16)
        self.pending[code] = pending
        return code

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?", 1)[0]
        self.requests.append(url)
        if url in (GITHUB_TOKEN_URL, GOOGLE_TOKEN_URL):
            return self._token(request, google=url == GOOGLE_TOKEN_URL)
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        pending = self.tokens.get(token)
        if url == GOOGLE_JWKS_URL:
            return httpx.Response(200, json={"keys": [self.key.as_dict(private=False)]})
        if pending is None:
            return httpx.Response(401, json={"message": "Bad credentials"})
        if url == GITHUB_USER_URL:
            return httpx.Response(
                200, json={"id": int(pending.subject), "login": "fixture", "name": pending.name}
            )
        if url == GITHUB_EMAILS_URL:
            emails = []
            if pending.email:
                emails = [
                    {"email": "other@example.test", "primary": False, "verified": True},
                    {"email": pending.email, "primary": True, "verified": True},
                ]
            return httpx.Response(200, json=emails)
        return httpx.Response(404)

    def _token(self, request: httpx.Request, *, google: bool) -> httpx.Response:
        form = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        pending = self.pending.pop(form.get("code", ""), None)
        if pending is None:
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        if challenge != pending.challenge:
            return httpx.Response(400, json={"error": "invalid_grant", "reason": "pkce"})
        access = secrets.token_urlsafe(16)
        self.tokens[access] = pending
        body: dict[str, Any] = {"access_token": access, "token_type": "bearer"}
        if google:
            now = int(dt.datetime.now(dt.UTC).timestamp())
            claims: dict[str, Any] = {
                "iss": "https://accounts.google.com",
                "aud": self.client_id,
                "sub": pending.subject,
                "iat": now,
                "exp": now + 3600,
                "nonce": pending.nonce,
                "email": pending.email,
                "email_verified": pending.email is not None,
                "name": pending.name,
            }
            claims.update(pending.claims)
            body["id_token"] = jwt.encode({"alg": "RS256", "kid": "fixture-key"}, claims, self.key)
            body["expires_in"] = 3600
        return httpx.Response(200, json=body)


class Browser:
    """A TestClient with its own cookie jar that sends Origin and the CSRF header."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    @property
    def csrf(self) -> str:
        return self.client.cookies.get("coverage_csrf") or ""

    def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        headers = {"Origin": PUBLIC_URL, "X-CSRF-Token": self.csrf}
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

    def put(self, url: str, headers: dict[str, str] | None = None, **kwargs: Any) -> httpx.Response:
        merged = {"Origin": PUBLIC_URL}
        merged.update(headers or {})
        response: httpx.Response = self.client.put(url, headers=merged, **kwargs)
        return response

    def delete(
        self, url: str, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        response: httpx.Response = self.client.delete(url, headers=self._headers(headers), **kwargs)
        return response

    def upload(self, data: bytes, name: str = "fixture.aff4l") -> dict[str, Any]:
        """Upload a container through the signed-URL flow and return its JSON."""
        ticket = self.post("/api/containers/uploads", json={"file_name": name, "size": len(data)})
        if ticket.status_code != 201:
            raise AssertionError(f"upload start failed: {ticket.status_code} {ticket.text}")
        info = ticket.json()
        sent = self.put(info["upload_url"], content=data, headers=info["headers"])
        if sent.status_code != 200:
            raise AssertionError(f"upload send failed: {sent.status_code} {sent.text}")
        completed = self.post(f"/api/containers/uploads/{info['upload_id']}/complete")
        if completed.status_code != 201:
            raise AssertionError(
                f"upload complete failed: {completed.status_code} {completed.text}"
            )
        body: dict[str, Any] = completed.json()
        return body

    def upload_evidence(self, run_id: int, data: bytes, name: str, content_type: str) -> int:
        """Upload manual-run evidence through the signed-URL flow and return its upload_id."""
        ticket = self.post(
            f"/api/runs/{run_id}/evidence-uploads",
            json={"file_name": name, "size": len(data), "content_type": content_type},
        )
        if ticket.status_code != 201:
            raise AssertionError(
                f"evidence upload start failed: {ticket.status_code} {ticket.text}"
            )
        info = ticket.json()
        sent = self.put(info["upload_url"], content=data, headers=info["headers"])
        if sent.status_code != 200:
            raise AssertionError(f"evidence upload send failed: {sent.status_code} {sent.text}")
        return int(info["upload_id"])

    def download(self, url: str, **kwargs: Any) -> httpx.Response:
        """Request a signed download URL and follow it to retrieve the object bytes."""
        ticket = self.get(url, **kwargs)
        if ticket.status_code != 200:
            return ticket
        return self.get(ticket.json()["url"])

    def sign_in(
        self,
        providers: FakeProviders,
        subject: str,
        *,
        provider: str = "github",
        name: str | None = "Fixture User",
        email: str | None = "fixture@example.test",
        next_path: str = "/runs",
    ) -> httpx.Response:
        """The whole sign-in: login redirect, provider round trip, callback."""
        login = self.client.get(
            f"/api/auth/{provider}/login", params={"next": next_path}, follow_redirects=False
        )
        if login.status_code != 302:
            raise AssertionError(f"sign-in did not start: {login.status_code} {login.text}")
        query = parse_qs(urlsplit(login.headers["location"]).query)
        code = providers.register(
            PendingSignIn(
                subject=subject,
                name=name,
                email=email,
                challenge=query["code_challenge"][0],
                nonce=query.get("nonce", [None])[0],
            )
        )
        response: httpx.Response = self.client.get(
            f"/api/auth/{provider}/callback",
            params={"code": code, "state": query["state"][0]},
            follow_redirects=False,
        )
        return response


class Clock:
    def __init__(self) -> None:
        self.offset = dt.timedelta(0)

    def __call__(self) -> dt.datetime:
        return dt.datetime.now(dt.UTC) + self.offset


def make_settings(
    database_url: str, schema: str, storage_dir: Path, providers: FakeProviders
) -> ApiSettings:
    """API settings for tests: one shared origin and fixture OAuth clients."""
    return ApiSettings(
        database_url=database_url,
        storage_dir=storage_dir,
        public_url=PUBLIC_URL,
        internal_secret=SecretStr(INTERNAL_SECRET),
        database_schema=schema,
        github_client_id="github-fixture-client",
        github_client_secret=SecretStr("github-fixture-secret"),
        google_client_id=providers.client_id,
        google_client_secret=SecretStr("google-fixture-secret"),
        admin_subjects=f"github:{ADMIN_SUBJECT}",
    )


def drain_queue(engine: Engine, store: ObjectStore, deferrer: RunDeferrer) -> int:
    """Execute every queued run the way the batch processor does; returns how many ran."""
    executed = 0
    adapters = fixture_adapters()
    limit = DEFAULT_LIMITS.max_container_bytes
    while True:
        with Session(engine, expire_on_commit=False) as session:
            queued = session.exec(
                select(Run.id).where(Run.status == RunStatus.QUEUED).order_by(col(Run.id))
            ).first()
            if queued is None:
                return executed
            outcome = claim_run(session, queued, dt.datetime.now(dt.UTC))
            session.commit()
            if outcome.status is not ClaimStatus.CLAIMED or outcome.run is None:
                continue
            claimed = outcome.run
            manifest = execute_run(
                adapters[claimed.verifier_key],
                claimed.recipe,
                store.get(claimed.mutated_container_key, max_bytes=limit),
                claimed.profile,
            )
            finish_run(session, deferrer, claimed.run_id, manifest, dt.datetime.now(dt.UTC))
            session.commit()
            executed += 1

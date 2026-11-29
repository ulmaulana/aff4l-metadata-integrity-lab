"""An authorization test for every endpoint (PRD F1 acceptance, CLAUDE.md).

Every route of the application is listed in ENDPOINTS; a route missing from
the table fails `test_every_route_is_covered`. For each route the tests check
unauthenticated access, the CSRF header and the Origin check on state-changing
requests (the double-submit CSRF cookie for registration and sign-in, which
have no session yet), suspended accounts, the admin role, the internal
secret, signed storage URLs, and that user B can never read, list or change
user A's containers, uploads, mutations, runs, run sets or share links.
"""

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import pytest
from fastapi import FastAPI
from sqlmodel import Session, select

from coverage_api.testing import INTERNAL_SECRET, ORIGIN, PASSWORD, Browser
from coverage_db.accounts import set_suspended
from coverage_db.models import User

pytestmark = pytest.mark.postgres

PNG = b"\x89PNG\r\n\x1a\n" + b"fixture screenshot bytes"
INTERNAL_HEADER = "X-Coverage-Internal-Secret"


def normalize(path: str) -> str:
    """A route template with its parameter names blanked: /api/runs/{} ."""
    return re.sub(r"\{[^}]+\}", "{}", path)


class Access(StrEnum):
    PUBLIC = "public"
    FORM = "form"  # no session: the double-submit CSRF cookie from GET /api/me, and Origin
    SIGNED_IN = "signed_in"  # suspended accounts are refused
    SIGNED_IN_ANY = "signed_in_any"  # suspended accounts may still sign out
    ADMIN = "admin"
    INTERNAL = "internal"  # X-Coverage-Internal-Secret only, never a session
    SIGNED_URL = "signed_url"  # a storage token the api signed


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str
    access: Access
    owned: bool = False
    """The path or body names a resource of user A; user B must get 404."""
    body: Callable[["World"], dict[str, Any]] | None = None
    shared: bool = False
    """The request carries the share token in the X-Share-Token header."""

    @property
    def route(self) -> tuple[str, str]:
        return self.method, normalize(self.path.split("?", 1)[0])

    @property
    def unsafe(self) -> bool:
        return self.method not in {"GET", "HEAD"}

    def url(self, world: "World") -> str:
        return self.path.format(**world.ids)


@dataclass
class World:
    ids: dict[str, Any] = field(default_factory=dict)


SHARE_HEADER = "X-Share-Token"


def _json(payload: Callable[["World"], dict[str, Any]]) -> Callable[["World"], dict[str, Any]]:
    return lambda world: {"json": payload(world)}


UPLOAD = _json(lambda w: {"file_name": "x.aff4l", "size": 1000})
EVIDENCE = _json(lambda w: {"file_name": "shot.png", "size": len(PNG), "content_type": "image/png"})
MANUAL = _json(lambda w: {"verdict": "valid", "tool_version": "2.11.0"})
SHARE = _json(lambda w: {"allow_rerun": False})
IMPORT = _json(lambda w: {"manifests": [{"mutation": "M1"}]})
REGISTER = _json(lambda w: {"username": "newcomer", "password": "a new fixture password"})
SIGN_IN = _json(lambda w: {"username": "alice", "password": PASSWORD})
PASSWORD_CHANGE = _json(
    lambda w: {"current_password": PASSWORD, "new_password": "a changed fixture password"}
)
MUTATION = _json(
    lambda w: {
        "source_container_id": w.ids["container_id"],
        "mutation": "M5",
        "hash_algorithm": "sha256",
        "signature_form": "cms",
        "verifiers": ["reference"],
    }
)
RUN_SET = _json(
    lambda w: {
        "name": "Cross-user attempt",
        "sources": [{"signature_form": "cms", "container_id": w.ids["container_id"]}],
        "mutations": ["M1"],
        "verifiers": ["reference"],
    }
)


ENDPOINTS: tuple[Endpoint, ...] = (
    Endpoint("GET", "/api/health", Access.PUBLIC),
    Endpoint("POST", "/api/auth/register", Access.FORM, body=REGISTER),
    Endpoint("POST", "/api/auth/login", Access.FORM, body=SIGN_IN),
    Endpoint("POST", "/api/auth/logout", Access.SIGNED_IN_ANY),
    Endpoint("POST", "/api/auth/logout-everywhere", Access.SIGNED_IN_ANY),
    Endpoint("GET", "/api/me", Access.PUBLIC),
    Endpoint("GET", "/api/account", Access.SIGNED_IN),
    Endpoint("POST", "/api/account/password", Access.SIGNED_IN, body=PASSWORD_CHANGE),
    Endpoint("GET", "/api/account/export", Access.SIGNED_IN_ANY),
    Endpoint("DELETE", "/api/account", Access.SIGNED_IN_ANY),
    Endpoint("GET", "/api/catalog", Access.PUBLIC),
    Endpoint("GET", "/api/verifiers", Access.PUBLIC),
    Endpoint("GET", "/api/samples", Access.PUBLIC),
    Endpoint("GET", "/api/containers", Access.SIGNED_IN),
    Endpoint("POST", "/api/containers/uploads", Access.SIGNED_IN, body=UPLOAD),
    Endpoint("POST", "/api/containers/uploads/{upload_id}/complete", Access.SIGNED_IN, owned=True),
    Endpoint("POST", "/api/containers/build", Access.SIGNED_IN),
    Endpoint("GET", "/api/containers/{container_id}", Access.SIGNED_IN, owned=True),
    Endpoint("DELETE", "/api/containers/{container_id}", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/containers/{container_id}/inspection", Access.SIGNED_IN, owned=True),
    Endpoint(
        "GET",
        "/api/containers/{container_id}/fields?member=information.turtle",
        Access.SIGNED_IN,
        owned=True,
    ),
    Endpoint("GET", "/api/containers/{container_id}/applicability", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/containers/{container_id}/download", Access.SIGNED_IN, owned=True),
    Endpoint("POST", "/api/mutations", Access.SIGNED_IN, owned=True, body=MUTATION),
    Endpoint("GET", "/api/mutations", Access.SIGNED_IN),
    Endpoint("GET", "/api/mutations/{mutation_id}", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/mutations/{mutation_id}/members", Access.SIGNED_IN, owned=True),
    Endpoint(
        "GET",
        "/api/mutations/{mutation_id}/diff?member=information.turtle",
        Access.SIGNED_IN,
        owned=True,
    ),
    Endpoint("GET", "/api/mutations/{mutation_id}/hash-impact", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/runs", Access.SIGNED_IN),
    Endpoint("POST", "/api/runs/process", Access.SIGNED_IN),
    Endpoint("GET", "/api/runs/{run_id}", Access.SIGNED_IN, owned=True),
    Endpoint("POST", "/api/runs/{run_id}/rerun", Access.SIGNED_IN, owned=True),
    Endpoint(
        "POST",
        "/api/runs/{manual_run_id}/evidence-uploads",
        Access.SIGNED_IN,
        owned=True,
        body=EVIDENCE,
    ),
    Endpoint(
        "POST", "/api/runs/{manual_run_id}/manual-result", Access.SIGNED_IN, owned=True, body=MANUAL
    ),
    Endpoint("GET", "/api/runs/{attachment_run_id}/attachment", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets", Access.SIGNED_IN),
    Endpoint("POST", "/api/run-sets", Access.SIGNED_IN, owned=True, body=RUN_SET),
    Endpoint("GET", "/api/run-sets/{run_set_id}", Access.SIGNED_IN, owned=True),
    Endpoint("DELETE", "/api/run-sets/{run_set_id}", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/matrix", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/export.csv", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/export.json", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/share-links", Access.SIGNED_IN, owned=True),
    Endpoint(
        "POST", "/api/run-sets/{run_set_id}/share-links", Access.SIGNED_IN, owned=True, body=SHARE
    ),
    Endpoint(
        "DELETE", "/api/run-sets/{run_set_id}/share-links/{link_id}", Access.SIGNED_IN, owned=True
    ),
    Endpoint("POST", "/api/run-sets/{run_set_id}/process", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/import-plan", Access.SIGNED_IN, owned=True),
    Endpoint(
        "POST", "/api/run-sets/{run_set_id}/imports", Access.SIGNED_IN, owned=True, body=IMPORT
    ),
    Endpoint("GET", "/api/shared/run-set", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/shared/matrix", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/shared/runs", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/shared/runs/{run_set_run_id}", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/shared/runs/{run_set_run_id}/attachment", Access.PUBLIC, shared=True),
    Endpoint("POST", "/api/shared/runs/{run_set_run_id}/rerun", Access.SIGNED_IN, shared=True),
    Endpoint("GET", "/api/shared/export.csv", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/shared/export.json", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/shared/containers/{container_id}/download", Access.PUBLIC, shared=True),
    Endpoint("GET", "/api/demo", Access.PUBLIC),
    Endpoint("GET", "/api/demo/matrix", Access.PUBLIC),
    Endpoint("GET", "/api/demo/runs", Access.PUBLIC),
    Endpoint("GET", "/api/demo/runs/{run_id}", Access.PUBLIC),
    Endpoint("GET", "/api/demo/export.csv", Access.PUBLIC),
    Endpoint("GET", "/api/demo/export.json", Access.PUBLIC),
    Endpoint("GET", "/api/demo/containers/{container_id}/download", Access.PUBLIC),
    Endpoint("GET", "/api/admin/queue", Access.ADMIN),
    Endpoint("GET", "/api/admin/verifiers", Access.ADMIN),
    Endpoint("GET", "/api/admin/users", Access.ADMIN),
    Endpoint("POST", "/api/admin/users/{user_id}/suspend", Access.ADMIN),
    Endpoint("POST", "/api/admin/users/{user_id}/unsuspend", Access.ADMIN),
    Endpoint("DELETE", "/api/admin/users/{user_id}", Access.ADMIN),
    Endpoint("GET", "/api/admin/audit", Access.ADMIN),
    Endpoint("POST", "/api/internal/process", Access.INTERNAL),
    Endpoint("POST", "/api/internal/maintenance", Access.INTERNAL),
    Endpoint("PUT", "/api/storage/local/{put_token}", Access.SIGNED_URL),
    Endpoint("GET", "/api/storage/local/{get_token}", Access.SIGNED_URL),
)

SESSION_ACCESS = {Access.SIGNED_IN, Access.SIGNED_IN_ANY, Access.ADMIN}
PROTECTED = [e for e in ENDPOINTS if e.access in SESSION_ACCESS]
UNSAFE_PROTECTED = [e for e in PROTECTED if e.unsafe]
OWNED = [e for e in ENDPOINTS if e.owned]
PUBLIC = [e for e in ENDPOINTS if e.access is Access.PUBLIC]
FORMS = [e for e in ENDPOINTS if e.access is Access.FORM]
ADMIN = [e for e in ENDPOINTS if e.access is Access.ADMIN]
INTERNAL = [e for e in ENDPOINTS if e.access is Access.INTERNAL]


def _ids(endpoints: list[Endpoint]) -> list[str]:
    return [f"{e.method} {e.path}" for e in endpoints]


def _send(browser: Browser, endpoint: Endpoint, world: World, **extra: Any) -> Any:
    kwargs = endpoint.body(world) if endpoint.body else {}
    headers = {SHARE_HEADER: str(world.ids["token"])} if endpoint.shared else {}
    headers.update(extra.pop("headers", {}))
    kwargs.update(extra)
    if headers:
        kwargs["headers"] = headers
    url = endpoint.url(world)
    if endpoint.method == "GET":
        return browser.get(url, follow_redirects=False, **kwargs)
    if endpoint.method == "POST":
        return browser.post(url, **kwargs)
    if endpoint.method == "PUT":
        return browser.put(url, **kwargs)
    return browser.delete(url, **kwargs)


def _token(ticket_url: str) -> str:
    return ticket_url.rsplit("/", 1)[1]


@pytest.fixture
def world(alice: Browser, cms_bytes: bytes, db: Session) -> World:
    container = alice.upload(cms_bytes)
    created = alice.post(
        "/api/mutations",
        json={
            "source_container_id": container["id"],
            "mutation": "M1",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference", "gemino"],
        },
    ).json()
    runs = {run["verifier"]["key"]: run["id"] for run in created["runs"]}
    ticket = alice.post(
        f"/api/runs/{runs['gemino']}/evidence-uploads",
        json={"file_name": "shot.png", "size": len(PNG), "content_type": "image/png"},
    ).json()
    assert alice.send_to_signed_url(ticket, PNG).status_code == 204
    recorded = alice.post(
        f"/api/runs/{runs['gemino']}/manual-result",
        json={
            "verdict": "invalid",
            "tool_version": "2.11.0",
            "evidence_upload_id": ticket["upload_id"],
        },
    )
    assert recorded.status_code == 200, recorded.text
    waiting = alice.post(
        "/api/mutations",
        json={
            "source_container_id": container["id"],
            "mutation": "M12",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["factum-rs"],
        },
    ).json()
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Alice's run set",
            "sources": [{"signature_form": "cms", "container_id": container["id"]}],
            "mutations": ["M1", "M12"],
            "verifiers": ["reference", "aff4-forensic"],
        },
    ).json()
    link = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={"allow_rerun": True})
    run_set_run = alice.get("/api/runs", params={"run_set_id": run_set["id"]}).json()["items"][0]
    pending = alice.post("/api/containers/uploads", json={"file_name": "p.zip", "size": 10}).json()
    download = alice.get(f"/api/containers/{container['id']}/download").json()
    alice_user = db.exec(select(User).where(User.username == "alice")).one()
    return World(
        ids={
            "container_id": container["id"],
            "upload_id": pending["upload_id"],
            "put_token": _token(pending["upload_url"]),
            "get_token": _token(download["url"]),
            "mutation_id": created["mutation"]["id"],
            "run_id": runs["reference"],
            "manual_run_id": waiting["runs"][0]["id"],
            "attachment_run_id": runs["gemino"],
            "run_set_id": run_set["id"],
            "run_set_run_id": run_set_run["id"],
            "link_id": link.json()["id"],
            "token": link.json()["token"],
            "user_id": alice_user.id,
        }
    )


@pytest.fixture
def placeholders(alice: Browser, db: Session) -> World:
    """Ids that exist nowhere: enough for checks that refuse before any lookup."""
    alice_user = db.exec(select(User).where(User.username == "alice")).one()
    missing = 987_654
    return World(
        ids={
            "container_id": missing,
            "upload_id": missing,
            "put_token": "t" * 40,
            "get_token": "t" * 40,
            "mutation_id": missing,
            "run_id": missing,
            "manual_run_id": missing,
            "attachment_run_id": missing,
            "run_set_id": missing,
            "run_set_run_id": missing,
            "link_id": missing,
            "token": "t" * 43,
            "user_id": alice_user.id,
        }
    )


def test_every_route_is_covered(app: FastAPI) -> None:
    routes = {
        (method.upper(), normalize(path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    listed = {endpoint.route for endpoint in ENDPOINTS}
    assert routes - listed == set(), "add the new routes to ENDPOINTS"
    assert listed - routes == set()


@pytest.mark.parametrize("endpoint", PROTECTED, ids=_ids(PROTECTED))
def test_unauthenticated_requests_are_refused(
    endpoint: Endpoint, anonymous: Browser, placeholders: World
) -> None:
    response = _send(anonymous, endpoint, placeholders)
    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "sign_in_required"


@pytest.mark.parametrize("endpoint", PUBLIC, ids=_ids(PUBLIC))
def test_public_endpoints_need_no_sign_in(
    endpoint: Endpoint, anonymous: Browser, placeholders: World
) -> None:
    response = _send(anonymous, endpoint, placeholders)
    assert response.status_code not in {401, 403}, response.text


@pytest.mark.parametrize("endpoint", FORMS, ids=_ids(FORMS))
def test_sign_in_forms_need_the_double_submit_csrf_token(
    endpoint: Endpoint, browser_factory: Callable[[], Browser], alice: Browser, placeholders: World
) -> None:
    fresh = browser_factory()
    kwargs = endpoint.body(placeholders) if endpoint.body else {}
    no_cookie = fresh.client.post(
        endpoint.url(placeholders), headers={"Origin": ORIGIN, "X-CSRF-Token": "x" * 43}, **kwargs
    )
    assert no_cookie.status_code == 403, no_cookie.text  # a header without the cookie
    assert no_cookie.json()["error"]["code"] == "csrf_failed"
    fresh.ensure_csrf_cookie()
    assert fresh.csrf
    for header in ("", "not-the-cookie"):
        refused = _send(fresh, endpoint, placeholders, headers={"X-CSRF-Token": header})
        assert refused.status_code == 403, refused.text
        assert refused.json()["error"]["code"] == "csrf_failed"
    accepted = _send(fresh, endpoint, placeholders)
    assert accepted.status_code in {200, 201}, accepted.text


@pytest.mark.parametrize("endpoint", UNSAFE_PROTECTED, ids=_ids(UNSAFE_PROTECTED))
def test_state_changing_requests_need_the_csrf_token(
    endpoint: Endpoint, alice: Browser, placeholders: World
) -> None:
    missing = _send(alice, endpoint, placeholders, headers={"X-CSRF-Token": ""})
    assert missing.status_code == 403, missing.text
    assert missing.json()["error"]["code"] == "csrf_failed"
    wrong = _send(alice, endpoint, placeholders, headers={"X-CSRF-Token": "not-the-token"})
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "csrf_failed"


@pytest.mark.parametrize(
    "endpoint",
    [e for e in ENDPOINTS if e.unsafe and e.access is not Access.INTERNAL],
    ids=_ids([e for e in ENDPOINTS if e.unsafe and e.access is not Access.INTERNAL]),
)
def test_state_changing_requests_need_the_site_origin(
    endpoint: Endpoint, alice: Browser, placeholders: World
) -> None:
    foreign = _send(alice, endpoint, placeholders, headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert foreign.json()["error"]["code"] == "origin_mismatch"
    kwargs = endpoint.body(placeholders) if endpoint.body else {}
    headers = {"X-CSRF-Token": alice.csrf}
    if endpoint.shared:
        headers[SHARE_HEADER] = str(placeholders.ids["token"])
    method = getattr(alice.client, endpoint.method.lower())
    without = method(endpoint.url(placeholders), headers=headers, **kwargs)
    assert without.status_code == 403
    assert without.json()["error"]["code"] == "origin_mismatch"


@pytest.mark.parametrize("endpoint", PROTECTED, ids=_ids(PROTECTED))
def test_suspended_accounts_are_refused(
    endpoint: Endpoint, bob: Browser, placeholders: World, db: Session
) -> None:
    user = db.exec(select(User).where(User.username == "bob")).one()
    set_suspended(db, user.id, True, dt.datetime.now(dt.UTC))
    db.commit()
    response = _send(bob, endpoint, placeholders)
    if endpoint.access is Access.SIGNED_IN_ANY:
        assert response.status_code == 200, response.text
    else:
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "account_suspended"


@pytest.mark.parametrize("endpoint", ADMIN, ids=_ids(ADMIN))
def test_admin_routes_need_the_admin_role(
    endpoint: Endpoint, bob: Browser, admin_browser: Browser, placeholders: World
) -> None:
    refused = _send(bob, endpoint, placeholders)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "admin_required"
    allowed = _send(admin_browser, endpoint, placeholders)
    assert allowed.status_code == 200, allowed.text


@pytest.mark.parametrize("endpoint", INTERNAL, ids=_ids(INTERNAL))
def test_internal_endpoints_need_the_secret_and_never_a_session(
    endpoint: Endpoint, anonymous: Browser, admin_browser: Browser, placeholders: World
) -> None:
    for browser, headers in (
        (anonymous, {}),
        (anonymous, {INTERNAL_HEADER: "wrong-secret"}),
        (anonymous, {INTERNAL_HEADER: INTERNAL_SECRET + "x"}),
        (admin_browser, {}),  # a valid admin session with CSRF and Origin is not enough
    ):
        refused = _send(browser, endpoint, placeholders, headers=headers)
        assert refused.status_code == 403, refused.text
        assert refused.json()["error"]["code"] == "internal_secret_invalid"
    call = anonymous.client.post(
        endpoint.url(placeholders), headers={INTERNAL_HEADER: INTERNAL_SECRET}
    )
    assert call.status_code == 200, call.text


def test_storage_urls_need_a_valid_token(anonymous: Browser, world: World) -> None:
    forged = anonymous.get(f"/api/storage/local/{world.ids['get_token']}x")
    assert forged.status_code == 403
    assert forged.json()["error"]["code"] == "signed_url_invalid"
    as_put = anonymous.put(f"/api/storage/local/{world.ids['get_token']}", content=b"x")
    assert as_put.status_code == 403  # a download token cannot upload
    download = anonymous.get(f"/api/storage/local/{world.ids['get_token']}")
    assert download.status_code == 200  # the signed URL itself is the authorization


@pytest.mark.parametrize("endpoint", OWNED, ids=_ids(OWNED))
def test_other_accounts_resources_are_not_found(
    endpoint: Endpoint, bob: Browser, alice: Browser, world: World
) -> None:
    response = _send(bob, endpoint, world)
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "not_found"
    assert alice.get(f"/api/containers/{world.ids['container_id']}").status_code == 200
    assert alice.get(f"/api/run-sets/{world.ids['run_set_id']}").status_code == 200
    links = alice.get(f"/api/run-sets/{world.ids['run_set_id']}/share-links").json()["links"]
    assert [link["active"] for link in links] == [True]


@pytest.mark.parametrize(
    "path", ["/api/containers", "/api/mutations", "/api/runs", "/api/run-sets"]
)
def test_lists_never_include_another_accounts_rows(path: str, bob: Browser, world: World) -> None:
    assert bob.get(path).json()["total"] == 0
    assert bob.get("/api/runs", params={"run_set_id": world.ids["run_set_id"]}).json()["total"] == 0


def test_account_export_contains_only_the_callers_rows(
    bob: Browser, world: World, cms_bytes: bytes
) -> None:
    bob.upload(cms_bytes)
    exported = bob.get("/api/account/export").json()["data"]
    assert len(exported["containers"]) == 1
    assert exported["containers"][0]["id"] != world.ids["container_id"]
    assert exported["mutations"] == []
    assert exported["runs"] == []
    (upload,) = exported["pending_uploads"]  # bob's own, kept until its signed URL expires
    assert upload["owner_id"] != world.ids["user_id"]
    assert upload["completed_at"] is not None
    assert "object_key" not in upload
    assert "storage_path" not in exported["containers"][0]


def test_origin_check_accepts_only_the_exact_public_origin(alice: Browser) -> None:
    for origin in (ORIGIN + ":443", "https://api.lab.test", "https://evil.example", "null"):
        response = alice.post("/api/auth/logout", headers={"Origin": origin})
        assert response.status_code == 403, origin
    assert alice.post("/api/auth/logout", headers={"Origin": ORIGIN.upper()}).status_code == 200


def test_no_cors_headers_are_sent(anonymous: Browser) -> None:
    response = anonymous.get("/api/catalog", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_share_tokens_are_accepted_only_in_the_header(
    anonymous: Browser, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    token = world.ids["token"]
    in_query = anonymous.get("/api/shared/run-set", params={"token": token})
    assert in_query.status_code == 422  # the header is required; a query token is ignored
    assert in_query.json()["error"]["code"] == "invalid_request"
    in_header = anonymous.get("/api/shared/run-set", headers={SHARE_HEADER: token})
    assert in_header.status_code == 200


@pytest.fixture
def shared_world(alice: Browser, cms_bytes: bytes) -> dict[str, Any]:
    """Alice's run set with an automated and a manual run (with evidence), shared with re-runs."""
    source = alice.upload(cms_bytes)
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Shared with examiners",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "profiles": [{"hash_algorithm": "sha256", "signature_form": "cms"}],
            "mutations": ["M12"],
            "verifiers": ["reference", "gemino"],
        },
    ).json()
    items = alice.get("/api/runs", params={"run_set_id": run_set["id"]}).json()["items"]
    by_verifier = {item["verifier"]["key"]: item["id"] for item in items}
    manual = by_verifier["gemino"]
    ticket = alice.post(
        f"/api/runs/{manual}/evidence-uploads",
        json={"file_name": "shot.png", "size": len(PNG), "content_type": "image/png"},
    ).json()
    assert alice.send_to_signed_url(ticket, PNG).status_code == 204
    recorded = alice.post(
        f"/api/runs/{manual}/manual-result",
        json={
            "verdict": "valid",
            "tool_version": "2.11.0",
            "evidence_upload_id": ticket["upload_id"],
        },
    )
    assert recorded.status_code == 200, recorded.text
    link = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={"allow_rerun": True})
    return {
        "run_set_id": run_set["id"],
        "automated": by_verifier["reference"],
        "manual": manual,
        "link_id": link.json()["id"],
        "token": link.json()["token"],
    }


def _shared(token: str) -> dict[str, str]:
    return {SHARE_HEADER: token}


def test_examiners_rerun_only_automated_owner_runs_and_once_per_link(
    alice: Browser, bob: Browser, shared_world: dict[str, Any]
) -> None:
    token = shared_world["token"]
    manual = bob.post(f"/api/shared/runs/{shared_world['manual']}/rerun", headers=_shared(token))
    assert manual.status_code == 409
    assert manual.json()["error"]["code"] == "rerun_not_supported"
    first = bob.post(f"/api/shared/runs/{shared_world['automated']}/rerun", headers=_shared(token))
    assert first.status_code == 201, first.text
    assert first.json()["requested_by_owner"] is False
    again = bob.post(f"/api/shared/runs/{shared_world['automated']}/rerun", headers=_shared(token))
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "rerun_exists"
    chained = bob.post(f"/api/shared/runs/{first.json()['id']}/rerun", headers=_shared(token))
    assert chained.status_code == 409
    assert chained.json()["error"]["code"] == "rerun_not_supported"
    other = alice.post(
        f"/api/run-sets/{shared_world['run_set_id']}/share-links", json={"allow_rerun": True}
    ).json()["token"]
    through_other = bob.post(
        f"/api/shared/runs/{shared_world['automated']}/rerun", headers=_shared(other)
    )
    assert through_other.status_code == 201  # one re-run per run and per link


def test_examiners_never_record_manual_results_or_upload_evidence(
    bob: Browser, anonymous: Browser, shared_world: dict[str, Any]
) -> None:
    token, manual = shared_world["token"], shared_world["manual"]
    for path, body in (
        (
            f"/api/runs/{manual}/evidence-uploads",
            {"file_name": "x.txt", "size": 5, "content_type": "text/plain"},
        ),
        (f"/api/runs/{manual}/manual-result", {"verdict": "invalid", "tool_version": "2.11.0"}),
    ):
        refused = bob.post(path, json=body)
        assert refused.status_code == 404, path
        assert refused.json()["error"]["code"] == "not_found"
    assert bob.get(f"/api/runs/{manual}/attachment").status_code == 404
    shared = anonymous.get(f"/api/shared/runs/{manual}/attachment", headers=_shared(token))
    assert shared.status_code == 200, shared.text
    assert anonymous.get(shared.json()["url"]).content == PNG  # evidence through the link only


def _assert_examiner_locked_out(
    bob: Browser, token: str, world: dict[str, Any], rerun_id: int
) -> None:
    for path in ("/api/shared/run-set", "/api/shared/runs", f"/api/shared/runs/{rerun_id}"):
        gone = bob.get(path, headers=_shared(token))
        assert gone.status_code == 404, path
        assert gone.json()["error"]["code"] == "share_link_invalid"
    attachment = bob.get(f"/api/shared/runs/{world['manual']}/attachment", headers=_shared(token))
    assert attachment.status_code == 404
    rerun = bob.post(f"/api/shared/runs/{world['automated']}/rerun", headers=_shared(token))
    assert rerun.status_code == 404
    assert bob.get(f"/api/runs/{rerun_id}").status_code == 404
    for path, body in (
        (
            f"/api/runs/{rerun_id}/evidence-uploads",
            {"file_name": "x.txt", "size": 5, "content_type": "text/plain"},
        ),
        (f"/api/runs/{rerun_id}/manual-result", {"verdict": "invalid", "tool_version": "1"}),
        (
            f"/api/runs/{world['manual']}/manual-result",
            {"verdict": "invalid", "tool_version": "1"},
        ),
    ):
        assert bob.post(path, json=body).status_code == 404, path


def test_examiner_access_ends_when_the_link_is_revoked(
    alice: Browser, bob: Browser, shared_world: dict[str, Any]
) -> None:
    token = shared_world["token"]
    rerun = bob.post(f"/api/shared/runs/{shared_world['automated']}/rerun", headers=_shared(token))
    assert rerun.status_code == 201
    revoked = alice.delete(
        f"/api/run-sets/{shared_world['run_set_id']}/share-links/{shared_world['link_id']}"
    )
    assert revoked.json()["active"] is False
    _assert_examiner_locked_out(bob, token, shared_world, rerun.json()["id"])


def test_examiner_access_ends_when_the_owner_is_suspended(
    bob: Browser, shared_world: dict[str, Any], db: Session
) -> None:
    token = shared_world["token"]
    rerun = bob.post(f"/api/shared/runs/{shared_world['automated']}/rerun", headers=_shared(token))
    assert rerun.status_code == 201
    owner = db.exec(select(User).where(User.username == "alice")).one()
    set_suspended(db, owner.id, True, dt.datetime.now(dt.UTC))
    db.commit()
    _assert_examiner_locked_out(bob, token, shared_world, rerun.json()["id"])


def test_examiner_reruns_never_change_the_owners_matrix(
    alice: Browser,
    bob: Browser,
    shared_world: dict[str, Any],
    worker: Callable[[], int],
) -> None:
    token, automated = shared_world["token"], shared_world["automated"]
    assert worker() == 1
    before = alice.get(f"/api/run-sets/{shared_world['run_set_id']}/matrix").json()
    rerun = bob.post(f"/api/shared/runs/{automated}/rerun", headers=_shared(token)).json()
    assert worker() == 1
    after = alice.get(f"/api/run-sets/{shared_world['run_set_id']}/matrix").json()
    assert after["cells"] == before["cells"]
    assert after["column_summaries"] == before["column_summaries"]
    cell = next(c for c in after["cells"] if c["verifier"] == "reference")
    assert cell["run_id"] == automated
    listed = bob.get("/api/shared/runs", headers=_shared(token)).json()["items"]
    examiner_runs = [item for item in listed if not item["requested_by_owner"]]
    assert [item["id"] for item in examiner_runs] == [rerun["id"]]
    assert examiner_runs[0]["status"] == "finished"

"""An authorization test for every endpoint (PRD F1 acceptance).

Every route of the application is listed in ENDPOINTS; a route missing from
the table fails `test_every_route_is_covered`. For each route the tests check:
unauthenticated access, the CSRF header and the Origin check on state-changing
requests, suspended accounts, the admin role, the internal secret header, and
that user B can never read, list or change user A's containers, mutations,
runs, run sets or share links.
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

from coverage_api.security import INTERNAL_SECRET_HEADER
from coverage_api.testing import INTERNAL_SECRET, PUBLIC_URL, Browser, FakeProviders
from coverage_db.accounts import set_suspended
from coverage_db.models import User

pytestmark = pytest.mark.postgres

PNG = b"\x89PNG\r\n\x1a\n" + b"fixture screenshot bytes"


def normalize(path: str) -> str:
    """A route template with its parameter names blanked: /api/runs/{} ."""
    return re.sub(r"\{[^}]+\}", "{}", path)


class Access(StrEnum):
    PUBLIC = "public"
    PUBLIC_FORM = "public_form"  # anonymous POST with double-submit CSRF and Origin check
    SIGNED_IN = "signed_in"  # suspended accounts are refused
    SIGNED_IN_ANY = "signed_in_any"  # suspended accounts may still sign out
    ADMIN = "admin"
    INTERNAL = "internal"  # X-Coverage-Internal-Secret only; never a user session


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str
    access: Access
    owned: bool = False
    """The path or body names a resource of user A; user B must get 404."""
    body: Callable[["World"], dict[str, Any]] | None = None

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
    """Resources of user A (alice) that user B (bob) must not reach."""

    ids: dict[str, Any] = field(default_factory=dict)


def _mutation_body(world: World) -> dict[str, Any]:
    return {
        "json": {
            "source_container_id": world.ids["container_id"],
            "mutation": "M5",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference"],
        }
    }


def _run_set_body(world: World) -> dict[str, Any]:
    return {
        "json": {
            "name": "Cross-user attempt",
            "sources": [{"signature_form": "cms", "container_id": world.ids["container_id"]}],
            "mutations": ["M1"],
            "verifiers": ["reference"],
        }
    }


def _manual_body(world: World) -> dict[str, Any]:
    return {"json": {"verdict": "valid", "tool_version": "fixture 1", "note": "seen"}}


def _evidence_upload_body(world: World) -> dict[str, Any]:
    return {"json": {"file_name": "shot.png", "size": len(PNG), "content_type": "image/png"}}


def _upload_start_body(world: World) -> dict[str, Any]:
    return {"json": {"file_name": "x.aff4l", "size": len(world.ids["container_bytes"])}}


def _share_body(world: World) -> dict[str, Any]:
    return {"json": {"allow_rerun": False}}


def _import_body(world: World) -> dict[str, Any]:
    return {"json": {"manifests": [{}]}}


def _password_change_body(world: World) -> dict[str, Any]:
    return {"json": {"current_password": "old-password", "new_password": "new-password-123"}}


ENDPOINTS: tuple[Endpoint, ...] = (
    Endpoint("GET", "/api/health", Access.PUBLIC),
    Endpoint("GET", "/api/auth/providers", Access.PUBLIC),
    Endpoint("GET", "/api/auth/{provider}/login", Access.PUBLIC),
    Endpoint("GET", "/api/auth/{provider}/callback", Access.PUBLIC),
    Endpoint("POST", "/api/auth/register", Access.PUBLIC_FORM),
    Endpoint("POST", "/api/auth/login", Access.PUBLIC_FORM),
    Endpoint("POST", "/api/auth/logout", Access.SIGNED_IN_ANY),
    Endpoint("POST", "/api/auth/logout-everywhere", Access.SIGNED_IN_ANY),
    Endpoint("GET", "/api/me", Access.PUBLIC),
    Endpoint("GET", "/api/account", Access.SIGNED_IN),
    Endpoint("GET", "/api/account/export", Access.SIGNED_IN),
    Endpoint("POST", "/api/account/password", Access.SIGNED_IN, body=_password_change_body),
    Endpoint("DELETE", "/api/account", Access.SIGNED_IN),
    Endpoint("GET", "/api/catalog", Access.PUBLIC),
    Endpoint("GET", "/api/verifiers", Access.PUBLIC),
    Endpoint("GET", "/api/samples", Access.PUBLIC),
    Endpoint("GET", "/api/containers", Access.SIGNED_IN),
    Endpoint("POST", "/api/containers/uploads", Access.SIGNED_IN, body=_upload_start_body),
    Endpoint(
        "POST",
        "/api/containers/uploads/{upload_id}/complete",
        Access.SIGNED_IN,
        owned=True,
    ),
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
    Endpoint("POST", "/api/mutations", Access.SIGNED_IN, owned=True, body=_mutation_body),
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
    Endpoint("GET", "/api/runs/{run_id}", Access.SIGNED_IN, owned=True),
    Endpoint("POST", "/api/runs/{run_id}/rerun", Access.SIGNED_IN, owned=True),
    Endpoint(
        "POST",
        "/api/runs/{manual_run_id}/evidence-uploads",
        Access.SIGNED_IN,
        owned=True,
        body=_evidence_upload_body,
    ),
    Endpoint(
        "POST",
        "/api/runs/{manual_run_id}/manual-result",
        Access.SIGNED_IN,
        owned=True,
        body=_manual_body,
    ),
    Endpoint("GET", "/api/runs/{attachment_run_id}/attachment", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets", Access.SIGNED_IN),
    Endpoint("POST", "/api/run-sets", Access.SIGNED_IN, owned=True, body=_run_set_body),
    Endpoint("GET", "/api/run-sets/{run_set_id}", Access.SIGNED_IN, owned=True),
    Endpoint("DELETE", "/api/run-sets/{run_set_id}", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/matrix", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/export.csv", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/export.json", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/share-links", Access.SIGNED_IN, owned=True),
    Endpoint(
        "POST",
        "/api/run-sets/{run_set_id}/share-links",
        Access.SIGNED_IN,
        owned=True,
        body=_share_body,
    ),
    Endpoint(
        "DELETE", "/api/run-sets/{run_set_id}/share-links/{link_id}", Access.SIGNED_IN, owned=True
    ),
    Endpoint("POST", "/api/run-sets/{run_set_id}/process", Access.SIGNED_IN, owned=True),
    Endpoint("GET", "/api/run-sets/{run_set_id}/import-plan", Access.SIGNED_IN, owned=True),
    Endpoint(
        "POST",
        "/api/run-sets/{run_set_id}/imports",
        Access.SIGNED_IN,
        owned=True,
        body=_import_body,
    ),
    Endpoint("GET", "/api/shared/run-set?token={token}", Access.PUBLIC),
    Endpoint("GET", "/api/shared/matrix?token={token}", Access.PUBLIC),
    Endpoint("GET", "/api/shared/runs?token={token}", Access.PUBLIC),
    Endpoint("GET", "/api/shared/runs/{run_set_run_id}?token={token}", Access.PUBLIC),
    Endpoint("POST", "/api/shared/runs/{run_set_run_id}/rerun?token={token}", Access.SIGNED_IN),
    Endpoint("GET", "/api/shared/export.csv?token={token}", Access.PUBLIC),
    Endpoint("GET", "/api/shared/export.json?token={token}", Access.PUBLIC),
    Endpoint("GET", "/api/shared/containers/{container_id}/download?token={token}", Access.PUBLIC),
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
    Endpoint("GET", "/api/admin/demo/import-plan", Access.ADMIN),
    Endpoint("POST", "/api/admin/demo/imports", Access.ADMIN, body=_import_body),
    Endpoint("POST", "/api/internal/process", Access.INTERNAL),
    Endpoint("POST", "/api/internal/maintenance", Access.INTERNAL),
)

PROTECTED = [
    e for e in ENDPOINTS if e.access not in {Access.PUBLIC, Access.PUBLIC_FORM, Access.INTERNAL}
]
PUBLIC_FORMS = [e for e in ENDPOINTS if e.access is Access.PUBLIC_FORM]
UNSAFE_PROTECTED = [e for e in PROTECTED if e.unsafe]
OWNED = [e for e in ENDPOINTS if e.owned]
INTERNAL = [e for e in ENDPOINTS if e.access is Access.INTERNAL]


def _ids(endpoints: list[Endpoint]) -> list[str]:
    return [f"{e.method} {e.path}" for e in endpoints]


def _send(browser: Browser, endpoint: Endpoint, world: World, **extra: Any) -> Any:
    kwargs = endpoint.body(world) if endpoint.body else {}
    kwargs.update(extra)
    url = endpoint.url(world)
    if endpoint.method == "GET":
        return browser.get(url, follow_redirects=False, **kwargs)
    if endpoint.method == "POST":
        return browser.post(url, **kwargs)
    return browser.delete(url, **kwargs)


@pytest.fixture
def world(alice: Browser, cms_bytes: bytes, db: Session) -> World:
    container = alice.upload(cms_bytes)
    pending_upload = alice.post(
        "/api/containers/uploads",
        json={"file_name": "pending.aff4l", "size": len(cms_bytes)},
    ).json()
    created = alice.post(
        "/api/mutations",
        json={
            "source_container_id": container["id"],
            "mutation": "M1",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["reference", "fixture-manual"],
        },
    ).json()
    runs = {run["verifier"]["key"]: run["id"] for run in created["runs"]}
    evidence_id = alice.upload_evidence(runs["fixture-manual"], PNG, "shot.png", "image/png")
    recorded = alice.post(
        f"/api/runs/{runs['fixture-manual']}/manual-result",
        json={"verdict": "invalid", "tool_version": "fixture 1", "evidence_upload_id": evidence_id},
    )
    assert recorded.status_code == 200, recorded.text
    waiting = alice.post(
        "/api/mutations",
        json={
            "source_container_id": container["id"],
            "mutation": "M12",
            "hash_algorithm": "sha256",
            "signature_form": "cms",
            "verifiers": ["fixture-manual"],
        },
    ).json()
    run_set = alice.post(
        "/api/run-sets",
        json={
            "name": "Alice's run set",
            "sources": [{"signature_form": "cms", "container_id": container["id"]}],
            "mutations": ["M1", "M12"],
            "verifiers": ["reference"],
        },
    ).json()
    link = alice.post(f"/api/run-sets/{run_set['id']}/share-links", json={"allow_rerun": True})
    run_set_run = alice.get("/api/runs", params={"run_set_id": run_set["id"]}).json()["items"][0]
    alice_user = db.exec(select(User).where(User.subject == "1001")).one()
    return World(
        ids={
            "provider": "github",
            "upload_id": pending_upload["upload_id"],
            "container_id": container["id"],
            "container_bytes": cms_bytes,
            "mutation_id": created["mutation"]["id"],
            "run_id": runs["reference"],
            "manual_run_id": waiting["runs"][0]["id"],
            "attachment_run_id": runs["fixture-manual"],
            "run_set_id": run_set["id"],
            "run_set_run_id": run_set_run["id"],
            "link_id": link.json()["id"],
            "token": link.json()["token"],
            "user_id": alice_user.id,
        }
    )


@pytest.fixture
def placeholders(alice: Browser, cms_bytes: bytes, db: Session) -> World:
    """Ids that exist nowhere: enough for checks that refuse before any lookup."""
    alice_user = db.exec(select(User).where(User.subject == "1001")).one()
    missing = 987_654
    return World(
        ids={
            "provider": "github",
            "upload_id": missing,
            "container_id": missing,
            "container_bytes": cms_bytes,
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


@pytest.mark.parametrize(
    "endpoint",
    [e for e in ENDPOINTS if e.access is Access.PUBLIC],
    ids=_ids([e for e in ENDPOINTS if e.access is Access.PUBLIC]),
)
def test_public_endpoints_need_no_sign_in(
    endpoint: Endpoint, anonymous: Browser, placeholders: World
) -> None:
    response = _send(anonymous, endpoint, placeholders)
    assert response.status_code not in {401, 403}, response.text


@pytest.mark.parametrize("endpoint", PUBLIC_FORMS, ids=_ids(PUBLIC_FORMS))
def test_public_form_endpoints_need_csrf_and_origin_not_sign_in(
    endpoint: Endpoint, anonymous: Browser, placeholders: World
) -> None:
    foreign = _send(anonymous, endpoint, placeholders, headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert foreign.json()["error"]["code"] == "origin_mismatch"
    missing_csrf = _send(anonymous, endpoint, placeholders, json={})
    assert missing_csrf.status_code == 403
    assert missing_csrf.json()["error"]["code"] == "csrf_failed"
    anonymous.get("/api/me")
    with_csrf = _send(
        anonymous,
        endpoint,
        placeholders,
        headers={"X-CSRF-Token": anonymous.csrf},
        json={},
    )
    assert with_csrf.status_code == 422, with_csrf.text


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


@pytest.mark.parametrize("endpoint", UNSAFE_PROTECTED, ids=_ids(UNSAFE_PROTECTED))
def test_state_changing_requests_need_the_site_origin(
    endpoint: Endpoint, alice: Browser, placeholders: World
) -> None:
    foreign = _send(alice, endpoint, placeholders, headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert foreign.json()["error"]["code"] == "origin_mismatch"
    kwargs = endpoint.body(placeholders) if endpoint.body else {}
    method = getattr(alice.client, endpoint.method.lower())
    without = method(endpoint.url(placeholders), headers={"X-CSRF-Token": alice.csrf}, **kwargs)
    assert without.status_code == 403
    assert without.json()["error"]["code"] == "origin_mismatch"


@pytest.mark.parametrize("endpoint", PROTECTED, ids=_ids(PROTECTED))
def test_suspended_accounts_are_refused(
    endpoint: Endpoint, bob: Browser, placeholders: World, db: Session
) -> None:
    user = db.exec(select(User).where(User.subject == "1002")).one()
    set_suspended(db, user.id, True, dt.datetime.now(dt.UTC))
    db.commit()
    response = _send(bob, endpoint, placeholders)
    if endpoint.access is Access.SIGNED_IN_ANY:
        assert response.status_code == 200, response.text
    else:
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "account_suspended"


ADMIN = [e for e in ENDPOINTS if e.access is Access.ADMIN]


@pytest.mark.parametrize("endpoint", ADMIN, ids=_ids(ADMIN))
def test_admin_routes_need_the_admin_role(
    endpoint: Endpoint, bob: Browser, admin_browser: Browser, placeholders: World
) -> None:
    refused = _send(bob, endpoint, placeholders)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "admin_required"
    allowed = _send(admin_browser, endpoint, placeholders)
    assert allowed.status_code not in {401, 403}, allowed.text


@pytest.mark.parametrize("endpoint", INTERNAL, ids=_ids(INTERNAL))
def test_internal_endpoints_require_secret_and_never_accept_sessions(
    endpoint: Endpoint,
    anonymous: Browser,
    alice: Browser,
    admin_browser: Browser,
    placeholders: World,
) -> None:
    for caller in (anonymous, alice, admin_browser):
        refused = _send(caller, endpoint, placeholders)
        assert refused.status_code == 403, refused.text
        assert refused.json()["error"]["code"] == "internal_auth_failed"
    wrong = anonymous.client.post(
        endpoint.url(placeholders), headers={INTERNAL_SECRET_HEADER: "wrong-secret"}
    )
    assert wrong.status_code == 403
    allowed = anonymous.client.post(
        endpoint.url(placeholders), headers={INTERNAL_SECRET_HEADER: INTERNAL_SECRET}
    )
    assert allowed.status_code == 200, allowed.text


@pytest.mark.parametrize("endpoint", OWNED, ids=_ids(OWNED))
def test_other_accounts_resources_are_not_found(
    endpoint: Endpoint, bob: Browser, alice: Browser, world: World
) -> None:
    response = _send(bob, endpoint, world)
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "not_found"
    # Nothing of alice's changed: her container, run set and link still answer.
    assert alice.get(f"/api/containers/{world.ids['container_id']}").status_code == 200
    assert alice.get(f"/api/run-sets/{world.ids['run_set_id']}").status_code == 200
    links = alice.get(f"/api/run-sets/{world.ids['run_set_id']}/share-links").json()["links"]
    assert [link["active"] for link in links] == [True]


@pytest.mark.parametrize(
    "path",
    ["/api/containers", "/api/mutations", "/api/runs", "/api/run-sets"],
)
def test_lists_never_include_another_accounts_rows(path: str, bob: Browser, world: World) -> None:
    assert bob.get(path).json()["total"] == 0
    assert bob.get("/api/runs", params={"run_set_id": world.ids["run_set_id"]}).json()["total"] == 0


def test_account_export_contains_only_the_callers_rows(
    alice: Browser, bob: Browser, world: World
) -> None:
    bob.upload(world.ids["container_bytes"])
    exported = bob.get("/api/account/export").json()["data"]
    assert len(exported["containers"]) == 1
    assert exported["containers"][0]["id"] != world.ids["container_id"]
    assert exported["mutations"] == []
    assert exported["runs"] == []
    assert "storage_path" not in exported["containers"][0]


def test_a_manual_result_of_another_account_cannot_be_recorded(
    bob: Browser, world: World, providers: FakeProviders
) -> None:
    response = bob.post(
        f"/api/runs/{world.ids['manual_run_id']}/manual-result",
        json={"verdict": "valid", "tool_version": "1"},
    )
    assert response.status_code == 404


def test_origin_check_accepts_only_the_public_origin(alice: Browser) -> None:
    for origin in (
        PUBLIC_URL + ":443",
        "https://api.lab.test",
        "https://evil.lab.test",
        "null",
    ):
        response = alice.post("/api/auth/logout", headers={"Origin": origin})
        assert response.status_code == 403, origin
    assert alice.post("/api/auth/logout", headers={"Origin": PUBLIC_URL.upper()}).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "https://sub.lab.test", PUBLIC_URL])
def test_api_emits_no_cors_headers_on_shared_origin(
    anonymous: Browser, alice: Browser, origin: str
) -> None:
    read = alice.get("/api/me", headers={"Origin": origin})
    assert "access-control-allow-origin" not in read.headers
    if origin != PUBLIC_URL:
        write = alice.post("/api/auth/logout-everywhere", headers={"Origin": origin})
        assert write.status_code == 403
        assert write.json()["error"]["code"] == "origin_mismatch"
        assert "access-control-allow-origin" not in write.headers
        assert alice.get("/api/me").json()["signed_in"] is True

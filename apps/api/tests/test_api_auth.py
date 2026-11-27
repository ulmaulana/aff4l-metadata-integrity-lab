import datetime as dt
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlmodel import Session, select

from coverage_api.routes.auth import safe_next_path
from coverage_api.testing import Browser, Clock, FakeProviders, PendingSignIn
from coverage_db.accounts import set_suspended
from coverage_db.audit import list_events
from coverage_db.enums import AuditAction, OAuthProvider, Role
from coverage_db.models import OAuthState, User, UserSession

pytestmark = pytest.mark.postgres


def set_cookie_headers(response_headers: list[tuple[str, str]], name: str) -> list[str]:
    return [
        value
        for key, value in response_headers
        if key.lower() == "set-cookie" and value.startswith(name + "=")
    ]


def test_github_sign_in_creates_an_account_and_a_server_side_session(
    anonymous: Browser, providers: FakeProviders, db: Session
) -> None:
    response = anonymous.sign_in(providers, "4242", name="Ada Fixture", email="ada@example.test")
    assert response.status_code == 302
    assert response.headers["location"] == "https://lab.test/runs"
    session_cookie = set_cookie_headers(response.headers.multi_items(), "coverage_session")[0]
    for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api"):
        assert attribute.lower() in session_cookie.lower()
    assert "domain=" not in session_cookie.lower()  # host-only on the api host
    csrf_cookie = set_cookie_headers(response.headers.multi_items(), "coverage_csrf")[0]
    assert "httponly" not in csrf_cookie.lower()
    assert "secure" in csrf_cookie.lower()
    assert "domain=lab.test" in csrf_cookie.lower()  # readable by the web on lab.test
    me = anonymous.get("/api/me").json()
    assert me["signed_in"] is True
    assert me["csrf_token"] == anonymous.csrf
    assert me["user"]["display_name"] == "Ada Fixture"
    assert me["user"]["email"] == "ada@example.test"
    assert me["user"]["provider"] == "github"
    user = db.exec(select(User)).one()
    assert user.subject == "4242"
    stored = db.exec(select(UserSession)).one()
    token = anonymous.client.cookies.get("coverage_session")
    assert token is not None
    assert token not in stored.token_hash
    assert db.exec(select(OAuthState)).all() == []
    assert list_events(db, action=AuditAction.SIGN_IN).total == 1


def test_pkce_challenge_and_state_are_sent_to_the_provider(
    anonymous: Browser, providers: FakeProviders
) -> None:
    login = anonymous.get("/api/auth/github/login", follow_redirects=False)
    target = urlsplit(login.headers["location"])
    query = parse_qs(target.query)
    assert target.netloc == "github.com"
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["state"][0]) >= 43
    assert query["redirect_uri"] == ["https://api.lab.test/api/auth/github/callback"]
    assert query["client_id"] == ["github-fixture-client"]


def test_google_sign_in_validates_the_id_token(
    anonymous: Browser, providers: FakeProviders, db: Session
) -> None:
    response = anonymous.sign_in(
        providers, "google-sub-1", provider="google", name="Grace Fixture", email="g@example.test"
    )
    assert response.status_code == 302
    assert response.headers["location"] == "https://lab.test/runs"
    user = db.exec(select(User)).one()
    assert user.provider is OAuthProvider.GOOGLE
    assert user.email == "g@example.test"


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "another-client"},
        {"iss": "https://accounts.example.test"},
        {"nonce": "a-different-nonce"},
        {"exp": 1_000_000_000},
    ],
)
def test_google_id_token_with_wrong_claims_is_refused(
    anonymous: Browser, providers: FakeProviders, db: Session, claims: dict[str, object]
) -> None:
    login = anonymous.get("/api/auth/google/login", follow_redirects=False)
    query = parse_qs(urlsplit(login.headers["location"]).query)
    pending = PendingSignIn(
        subject="google-sub-2",
        name=None,
        email=None,
        challenge=query["code_challenge"][0],
        nonce=query["nonce"][0],
        claims=dict(claims),
    )
    code = providers.register(pending)
    response = anonymous.get(
        "/api/auth/google/callback",
        params={"code": code, "state": query["state"][0]},
        follow_redirects=False,
    )
    assert response.headers["location"] == "https://lab.test/?sign_in_error=invalid_id_token"
    assert db.exec(select(User)).all() == []


def test_callback_needs_the_state_cookie_of_the_same_browser(
    browser_factory: Callable[[], Browser], providers: FakeProviders, db: Session
) -> None:
    victim, attacker = browser_factory(), browser_factory()
    login = attacker.get("/api/auth/github/login", follow_redirects=False)
    query = parse_qs(urlsplit(login.headers["location"]).query)
    code = providers.register(PendingSignIn("6666", None, None, query["code_challenge"][0], None))
    response = victim.get(
        "/api/auth/github/callback",
        params={"code": code, "state": query["state"][0]},
        follow_redirects=False,
    )
    assert response.headers["location"] == "https://lab.test/?sign_in_error=state_mismatch"
    assert db.exec(select(User)).all() == []


def test_a_state_cannot_be_used_twice(anonymous: Browser, providers: FakeProviders) -> None:
    login = anonymous.get("/api/auth/github/login", follow_redirects=False)
    query = parse_qs(urlsplit(login.headers["location"]).query)
    state = query["state"][0]
    code = providers.register(PendingSignIn("7777", None, None, query["code_challenge"][0], None))
    first = anonymous.get(
        "/api/auth/github/callback", params={"code": code, "state": state}, follow_redirects=False
    )
    assert first.headers["location"] == "https://lab.test/"
    anonymous.client.cookies.set(
        "coverage_oauth_state", state, domain="api.lab.test", path="/api/auth"
    )
    again = anonymous.get(
        "/api/auth/github/callback", params={"code": code, "state": state}, follow_redirects=False
    )
    assert again.headers["location"] == "https://lab.test/?sign_in_error=state_mismatch"


def test_provider_errors_and_cancellation_redirect_with_a_code(
    anonymous: Browser, providers: FakeProviders
) -> None:
    login = anonymous.get("/api/auth/github/login", follow_redirects=False)
    state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
    cancelled = anonymous.get(
        "/api/auth/github/callback",
        params={"error": "access_denied", "state": state},
        follow_redirects=False,
    )
    assert cancelled.headers["location"] == "https://lab.test/?sign_in_error=cancelled"
    login = anonymous.get("/api/auth/github/login", follow_redirects=False)
    state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
    bad_code = anonymous.get(
        "/api/auth/github/callback",
        params={"code": "unknown-code", "state": state},
        follow_redirects=False,
    )
    assert bad_code.headers["location"] == "https://lab.test/?sign_in_error=provider_error"


def test_suspended_and_deleted_accounts_cannot_sign_in(
    browser_factory: Callable[[], Browser], providers: FakeProviders, db: Session
) -> None:
    first = browser_factory()
    first.sign_in(providers, "8001")
    user = db.exec(select(User).where(User.subject == "8001")).one()
    set_suspended(db, user.id, True, dt.datetime.now(dt.UTC))
    db.commit()
    again = browser_factory().sign_in(providers, "8001")
    assert again.headers["location"] == "https://lab.test/?sign_in_error=account_suspended"
    assert first.get("/api/me").json()["user"]["suspended"] is True
    assert first.get("/api/account").json()["error"]["code"] == "account_suspended"

    deleting = browser_factory()
    deleting.sign_in(providers, "8002")
    assert deleting.delete("/api/account").status_code == 200
    after = browser_factory().sign_in(providers, "8002")
    assert after.headers["location"] == "https://lab.test/?sign_in_error=account_deleted"


def test_admin_role_comes_from_the_configured_subjects(
    admin_browser: Browser, alice: Browser
) -> None:
    assert admin_browser.get("/api/me").json()["user"]["is_admin"] is True
    assert admin_browser.get("/api/me").json()["user"]["role"] == Role.ADMIN.value
    assert alice.get("/api/me").json()["user"]["is_admin"] is False


def test_unconfigured_provider_and_provider_list(anonymous: Browser) -> None:
    providers = anonymous.get("/api/auth/providers").json()["providers"]
    assert [item["provider"] for item in providers] == ["github", "google"]
    assert anonymous.get("/api/auth/gitlab/login", follow_redirects=False).status_code == 422


def test_sign_out_ends_this_session_only(
    browser_factory: Callable[[], Browser], providers: FakeProviders
) -> None:
    laptop, phone = browser_factory(), browser_factory()
    laptop.sign_in(providers, "9100")
    phone.sign_in(providers, "9100")
    response = laptop.post("/api/auth/logout")
    assert response.status_code == 200
    assert laptop.get("/api/me").json()["signed_in"] is False
    assert phone.get("/api/me").json()["signed_in"] is True


def test_sign_out_everywhere_ends_every_session(
    browser_factory: Callable[[], Browser], providers: FakeProviders
) -> None:
    laptop, phone = browser_factory(), browser_factory()
    laptop.sign_in(providers, "9200")
    phone.sign_in(providers, "9200")
    response = laptop.post("/api/auth/logout-everywhere")
    assert response.json() == {"signed_out": True, "sessions_ended": 2}
    assert phone.get("/api/me").json()["signed_in"] is False


def test_sessions_expire_after_14_idle_days_and_activity_extends_them(
    alice: Browser, clock: Clock
) -> None:
    clock.offset = dt.timedelta(days=13)
    assert alice.get("/api/me").json()["signed_in"] is True
    clock.offset = dt.timedelta(days=26)
    assert alice.get("/api/me").json()["signed_in"] is True
    clock.offset = dt.timedelta(days=41)
    assert alice.get("/api/me").json()["signed_in"] is False


def test_renewed_session_cookie_is_sent_when_the_expiry_moves(alice: Browser, clock: Clock) -> None:
    clock.offset = dt.timedelta(hours=1)
    response = alice.get("/api/me")
    assert set_cookie_headers(response.headers.multi_items(), "coverage_session")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "/"),
        ("/runs?x=1", "/runs?x=1"),
        ("//evil.example", "/"),
        ("https://evil.example", "/"),
        ("/\\evil", "/"),
        ("/api/admin/users", "/"),
        ("/ok path", "/"),
        ("/" + "a" * 600, "/"),
    ],
)
def test_return_paths_stay_on_this_site(value: str | None, expected: str) -> None:
    assert safe_next_path(value) == expected

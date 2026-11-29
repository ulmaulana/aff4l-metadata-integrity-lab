"""Registration, sign-in, password change, sessions and the current account (PRD F1)."""

import datetime as dt
import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from coverage_api import manage
from coverage_api.context import ApiContext
from coverage_api.routes import account as account_routes
from coverage_api.routes import auth as auth_routes
from coverage_api.testing import PASSWORD, Browser, Clock
from coverage_api.throttle import DEFAULT_AUTH_LIMITS, count_registration
from coverage_db import credentials
from coverage_db.accounts import (
    IssuedSession,
    create_session,
    create_user,
    ensure_system_user,
    set_suspended,
)
from coverage_db.audit import list_events
from coverage_db.enums import AuditAction
from coverage_db.models import AuditEvent, User, UserSession

pytestmark = pytest.mark.postgres

NOW = dt.datetime(2026, 11, 29, 9, 0, 0, tzinfo=dt.UTC)


def set_cookie_headers(response_headers: list[tuple[str, str]], name: str) -> list[str]:
    return [
        value
        for key, value in response_headers
        if key.lower() == "set-cookie" and value.startswith(name + "=")
    ]


def user_row(db: Session, username: str) -> User:
    db.rollback()  # see the API's commits
    return db.exec(select(User).where(User.username == username)).one()


@pytest.fixture
def real_limits(context: ApiContext) -> ApiContext:
    """The production throttles (conftest raises the registration limit for fixtures)."""
    context.auth_limits = DEFAULT_AUTH_LIMITS
    return context


@pytest.fixture
def derivations(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Records every Argon2id derivation: 'hash' (a new hash) or 'verify' (a check)."""
    seen: list[str] = []
    real_hash, real_verify = credentials.hash_password, credentials.verify_password

    def counted_hash(
        password: str, profile: credentials.Argon2Profile = credentials.CURRENT_PROFILE
    ) -> str:
        seen.append("hash")
        return real_hash(password, profile)

    def counted_verify(password: str, stored: str) -> bool:
        seen.append("verify")
        return real_verify(password, stored)

    monkeypatch.setattr(credentials, "hash_password", counted_hash)
    monkeypatch.setattr(credentials, "verify_password", counted_verify)
    yield seen


# --- registration ---------------------------------------------------------------------------


def test_registration_creates_an_account_and_signs_it_in(anonymous: Browser, db: Session) -> None:
    me = anonymous.get("/api/me")
    assert me.json() == {"signed_in": False, "user": None}
    assert set_cookie_headers(me.headers.multi_items(), "coverage_csrf")  # for the form
    response = anonymous.register("Ada_Fixture", display_name="Ada Fixture")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["signed_in"] is True
    assert body["user"]["username"] == "ada_fixture"  # stored lower-case
    assert body["user"]["display_name"] == "Ada Fixture"
    assert body["user"]["is_admin"] is False
    session_cookie = set_cookie_headers(response.headers.multi_items(), "coverage_session")[0]
    for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api"):
        assert attribute.lower() in session_cookie.lower()
    assert "domain=" not in session_cookie.lower()  # host-only on the api host
    csrf_cookie = set_cookie_headers(response.headers.multi_items(), "coverage_csrf")[0]
    assert "httponly" not in csrf_cookie.lower()
    assert "secure" in csrf_cookie.lower()
    me_after = anonymous.get("/api/me").json()
    assert me_after == body
    assert set(me_after["user"]) == {
        "id",
        "username",
        "display_name",
        "is_admin",
        "suspended",
        "created_at",
    }
    user = user_row(db, "ada_fixture")
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert PASSWORD not in user.password_hash
    assert user.password_changed_at is not None
    assert not user.is_system
    token = anonymous.client.cookies.get("coverage_session")
    assert token is not None
    assert token not in db.exec(select(UserSession)).one().token_hash
    assert list_events(db, action=AuditAction.REGISTER).total == 1


def test_a_blank_display_name_becomes_the_username(anonymous: Browser) -> None:
    response = anonymous.register("grace", display_name="   ")
    assert response.json()["user"]["display_name"] == "grace"


@pytest.mark.parametrize(
    ("username", "password", "display_name", "code"),
    [
        ("ab", PASSWORD, None, "username_invalid"),
        ("a" * 33, PASSWORD, None, "username_invalid"),
        ("-ada", PASSWORD, None, "username_invalid"),
        ("_ada", PASSWORD, None, "username_invalid"),
        ("ada lovelace", PASSWORD, None, "username_invalid"),
        ("ad\u00e1", PASSWORD, None, "username_invalid"),
        ("\u212aelvin", PASSWORD, None, "username_invalid"),  # the Kelvin sign is not k
        ("", PASSWORD, None, "username_invalid"),
        ("admin", PASSWORD, None, "username_reserved"),
        ("Administrator", PASSWORD, None, "username_reserved"),
        ("demo", PASSWORD, None, "username_reserved"),
        ("examiner", PASSWORD, None, "username_reserved"),
        ("GitHub-1001", PASSWORD, None, "username_reserved"),
        ("google-110", PASSWORD, None, "username_reserved"),
        ("ada", "nine char", None, "password_too_short"),
        ("ada", "x" * 129, None, "password_too_long"),
        ("ada", "x" * 2000, None, "password_too_long"),
        ("lovelace-ada", "LOVELACE-ADA", None, "password_matches_username"),
        ("ada", PASSWORD, "x" * 65, "display_name_invalid"),
        ("ada", PASSWORD, "Ada\u202eecalevol", "display_name_invalid"),
        ("ada", PASSWORD, "Ada\nLovelace", "display_name_invalid"),
    ],
)
def test_registration_refuses_names_and_passwords_that_break_the_rules(
    anonymous: Browser,
    db: Session,
    username: str,
    password: str,
    display_name: str | None,
    code: str,
) -> None:
    response = anonymous.register(username, password, display_name=display_name)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code
    assert "coverage_session" not in anonymous.client.cookies
    db.rollback()
    assert db.exec(select(User)).all() == []


def test_password_lengths_count_after_nfkc_normalization(
    browser_factory: Callable[[], Browser],
) -> None:
    # Ten fullwidth letters are ten characters; the ligature U+FB03 becomes three.
    assert browser_factory().register("wide", "\uff41" * 10).status_code == 201
    short = browser_factory().register("lig", "\ufb03" * 3)
    assert short.json()["error"]["code"] == "password_too_short"  # 9 characters after NFKC
    assert browser_factory().register("lig", "\ufb03" * 4).status_code == 201  # 12
    assert browser_factory().sign_in("wide", "a" * 10).status_code == 200  # NFKC of the form
    assert browser_factory().sign_in("lig", "ffi" * 4).status_code == 200


def test_a_taken_username_is_refused_case_insensitively(
    alice: Browser, browser_factory: Callable[[], Browser], db: Session
) -> None:
    response = browser_factory().register("ALICE", "another fixture password")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "username_taken"
    db.rollback()
    assert len(db.exec(select(User)).all()) == 1


def test_registering_while_signed_in_replaces_the_session(alice: Browser, db: Session) -> None:
    old = alice.client.cookies.get("coverage_session")
    assert alice.register("alice-second").status_code == 201
    assert alice.client.cookies.get("coverage_session") != old
    db.rollback()
    assert len(db.exec(select(UserSession)).all()) == 1  # alice's old session ended
    assert alice.get("/api/me").json()["user"]["username"] == "alice-second"


# --- sign-in ----------------------------------------------------------------------------------


def test_sign_in_issues_a_new_session_and_ends_the_presented_one(
    alice: Browser, browser_factory: Callable[[], Browser], db: Session
) -> None:
    before = alice.client.cookies.get("coverage_session")
    response = alice.sign_in("alice")
    assert response.status_code == 200, response.text
    assert response.json()["user"]["username"] == "alice"
    after = alice.client.cookies.get("coverage_session")
    assert after is not None
    assert after != before
    stale = browser_factory()
    stale.client.cookies.set("coverage_session", str(before), domain="lab.test", path="/api")
    assert stale.get("/api/me").json()["signed_in"] is False  # the old id no longer works
    db.rollback()
    assert len(db.exec(select(UserSession)).all()) == 1
    assert list_events(db, action=AuditAction.SIGN_IN).total == 1


def test_usernames_are_compared_case_insensitively_at_sign_in(
    alice: Browser, browser_factory: Callable[[], Browser]
) -> None:
    assert browser_factory().sign_in("  Alice ").status_code == 200


def _refusal(response: Any) -> tuple[int, Any, list[str]]:
    cookies = [
        value.split("=", 1)[0]
        for key, value in response.headers.multi_items()
        if key.lower() == "set-cookie"
    ]
    return response.status_code, response.json(), cookies


def test_a_wrong_password_and_an_unknown_username_get_the_same_answer_after_the_same_work(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    derivations: list[str],
    db: Session,
) -> None:
    derivations.clear()
    wrong = browser_factory().sign_in("alice", "not the fixture password")
    assert derivations == ["verify"]
    derivations.clear()
    unknown = browser_factory().sign_in("nobody-here", "not the fixture password")
    assert derivations == ["hash"]  # a throwaway hash: one derivation as well
    derivations.clear()
    malformed = browser_factory().sign_in("no such name!", "not the fixture password")
    assert derivations == ["hash"]
    derivations.clear()
    too_long = browser_factory().sign_in("alice", "x" * 600)
    assert derivations == ["hash"]
    assert _refusal(wrong) == _refusal(unknown) == _refusal(malformed) == _refusal(too_long)
    status, body, cookies = _refusal(wrong)
    assert status == 401
    assert body["error"]["code"] == "invalid_credentials"
    assert cookies == []
    failures = list_events(db, action=AuditAction.SIGN_IN_FAILED).items
    assert len(failures) == 4
    for event in failures:
        assert event.actor_id is None
        assert event.target_id is None
        assert event.details == {"reason": "invalid_credentials"}


def test_system_deleted_and_passwordless_accounts_cannot_sign_in(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    db: Session,
    derivations: list[str],
) -> None:
    unknown = _refusal(browser_factory().sign_in("nobody-here"))
    ensure_system_user(db, NOW)
    create_user(db, username="github-4242", display_name="Migrated", password_hash=None, now=NOW)
    db.commit()
    deleting = browser_factory()
    assert deleting.register("leaving").status_code == 201
    assert deleting.delete("/api/account").status_code == 200
    for username in ("demo", "github-4242", "leaving"):
        derivations.clear()
        response = browser_factory().sign_in(username)
        assert derivations == ["hash"], username
        assert _refusal(response) == unknown, username


def test_suspended_accounts_sign_in_to_export_and_delete_only(
    alice: Browser, browser_factory: Callable[[], Browser], db: Session
) -> None:
    set_suspended(db, user_row(db, "alice").id, True, NOW)
    db.commit()
    again = browser_factory()
    response = again.sign_in("alice")
    assert response.status_code == 200
    assert response.json()["user"]["suspended"] is True
    assert again.get("/api/account").json()["error"]["code"] == "account_suspended"
    assert again.get("/api/containers").status_code == 403
    assert again.get("/api/account/export").status_code == 200
    assert again.delete("/api/account").status_code == 200


def test_a_stored_hash_with_old_parameters_is_upgraded_at_sign_in(
    anonymous: Browser, browser_factory: Callable[[], Browser], db: Session
) -> None:
    old = credentials.hash_password(
        PASSWORD, credentials.Argon2Profile(memory_cost_kib=8192, iterations=1)
    )
    create_user(db, username="veteran", display_name="Veteran", password_hash=old, now=NOW)
    db.commit()
    assert anonymous.sign_in("veteran").status_code == 200
    stored = user_row(db, "veteran").password_hash
    assert stored is not None
    assert stored != old
    assert stored.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert not credentials.needs_rehash(stored)
    assert browser_factory().sign_in("veteran").status_code == 200


# --- throttling ---------------------------------------------------------------------------------


def test_failed_sign_ins_are_throttled_per_username_for_a_while(
    alice: Browser, browser_factory: Callable[[], Browser], real_limits: ApiContext, clock: Clock
) -> None:
    now = clock()
    clock.offset = now.replace(minute=0, second=1, microsecond=0) - now  # one 15-minute window
    browser = browser_factory()
    for _ in range(9):
        assert browser.sign_in("alice", "a wrong password").status_code == 401
    assert browser.sign_in("alice").status_code == 200  # a success does not count
    assert browser.sign_in("alice", "a wrong password").status_code == 401  # the 10th failure
    throttled = browser.sign_in("alice", "a wrong password")
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "too_many_attempts"
    assert 1 <= int(throttled.headers["retry-after"]) <= 15 * 60
    assert browser_factory().sign_in("alice").status_code == 429  # even the right password
    assert browser_factory().sign_in("bob-other", "a wrong password").status_code == 401
    clock.offset += dt.timedelta(minutes=15)
    assert browser_factory().sign_in("alice").status_code == 200  # never a permanent lock


def test_failed_sign_ins_are_throttled_per_client_address(
    browser_factory: Callable[[], Browser], real_limits: ApiContext, clock: Clock
) -> None:
    now = clock()
    clock.offset = now.replace(minute=0, second=1, microsecond=0) - now
    browser = browser_factory()
    for number in range(30):
        assert browser.sign_in(f"guess-{number}", "a wrong password").status_code == 401
    throttled = browser.sign_in("guess-30", "a wrong password")
    assert throttled.status_code == 429
    assert "retry-after" in throttled.headers


def test_registrations_are_limited_per_client_address(
    browser_factory: Callable[[], Browser], real_limits: ApiContext, clock: Clock, db: Session
) -> None:
    now = clock()
    clock.offset = now.replace(minute=0, second=1, microsecond=0) - now  # one clock hour
    assert browser_factory().register("ab").status_code == 422  # refused input does not count
    for number in range(4):
        assert browser_factory().register(f"user-{number}").status_code == 201
    assert browser_factory().register("user-0").status_code == 409  # a taken name counts
    throttled = browser_factory().register("user-5")
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "too_many_attempts"
    assert 1 <= int(throttled.headers["retry-after"]) <= 3600
    db.rollback()
    assert len(db.exec(select(User)).all()) == 4
    clock.offset += dt.timedelta(hours=1)
    assert browser_factory().register("user-5").status_code == 201


def test_ipv6_clients_are_counted_by_their_64(
    context: ApiContext, real_limits: ApiContext, db: Session
) -> None:
    key = context.rate_limit_key
    for host in range(5):
        assert count_registration(
            db, key, f"2001:db8:1:2::{host + 1}", NOW, real_limits.auth_limits
        ).allowed
    assert not count_registration(
        db, key, "2001:db8:1:2:ffff::9", NOW, real_limits.auth_limits
    ).allowed
    assert count_registration(db, key, "2001:db8:1:3::1", NOW, real_limits.auth_limits).allowed
    db.rollback()


# --- password change ---------------------------------------------------------------------------


def test_a_password_change_ends_every_other_session_and_replaces_this_one(
    browser_factory: Callable[[], Browser], db: Session
) -> None:
    laptop, phone = browser_factory(), browser_factory()
    assert laptop.register("frances").status_code == 201
    assert phone.sign_in("frances").status_code == 200
    before = laptop.client.cookies.get("coverage_session")
    response = laptop.post(
        "/api/account/password",
        json={"current_password": PASSWORD, "new_password": "a brand new password"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"changed": True, "other_sessions_ended": 1}
    assert laptop.client.cookies.get("coverage_session") != before
    assert laptop.get("/api/me").json()["signed_in"] is True
    assert phone.get("/api/me").json()["signed_in"] is False
    assert browser_factory().sign_in("frances").status_code == 401
    assert browser_factory().sign_in("frances", "a brand new password").status_code == 200
    assert list_events(db, action=AuditAction.PASSWORD_CHANGE).total == 1


@pytest.mark.parametrize(
    ("current", "new", "code"),
    [
        ("not the password", "a brand new password", "current_password_invalid"),
        (PASSWORD, "too short", "password_too_short"),
        (PASSWORD, "y" * 129, "password_too_long"),
        (PASSWORD, "ALICE-LONGNAME", "password_matches_username"),
    ],
)
def test_a_password_change_checks_the_current_password_and_the_rules(
    browser_factory: Callable[[], Browser], current: str, new: str, code: str
) -> None:
    browser = browser_factory()
    assert browser.register("alice-longname").status_code == 201
    response = browser.post(
        "/api/account/password", json={"current_password": current, "new_password": new}
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code
    assert browser_factory().sign_in("alice-longname").status_code == 200  # unchanged


def test_wrong_current_passwords_are_throttled_like_sign_ins(
    alice: Browser, real_limits: ApiContext, clock: Clock
) -> None:
    now = clock()
    clock.offset = now.replace(minute=0, second=1, microsecond=0) - now
    body = {"current_password": "not the password", "new_password": "a brand new password"}
    for _ in range(10):
        assert alice.post("/api/account/password", json=body).status_code == 422
    throttled = alice.post("/api/account/password", json=body)
    assert throttled.status_code == 429
    assert "retry-after" in throttled.headers


# --- passwords never leave the request ------------------------------------------------------------


SECRET_PASSWORD = "Sentinel-Passw0rd-7f3a"  # a fixture whose echo the test looks for


def test_no_response_log_or_audit_event_ever_holds_a_submitted_password(
    anonymous: Browser,
    browser_factory: Callable[[], Browser],
    caplog: pytest.LogCaptureFixture,
    db: Session,
) -> None:
    anonymous.ensure_csrf_cookie()
    numeric = 98_765_432_109_876_543
    responses = []
    with caplog.at_level(logging.INFO):
        responses += [
            anonymous.register("sentinel", SECRET_PASSWORD),  # 201
            browser_factory().register("sentinel", SECRET_PASSWORD),  # 409
            browser_factory().register("admin", SECRET_PASSWORD),  # 422 username_reserved
            browser_factory().register("sentinel-2", SECRET_PASSWORD + "x" * 200),  # too long
            browser_factory().register(SECRET_PASSWORD, SECRET_PASSWORD),  # matches username
            browser_factory().sign_in("sentinel", SECRET_PASSWORD + "!"),  # 401
            browser_factory().sign_in("sentinel", SECRET_PASSWORD),  # 200
        ]
        raw = [
            # 422 validation errors: FastAPI puts the rejected input into its error
            # details; the API's error format must never return it.
            {"username": "sentinel", "password": numeric},
            {"username": "sentinel", "password": [SECRET_PASSWORD]},
            {"username": ["sentinel"], "password": SECRET_PASSWORD},
            {"username": "sentinel", "password": SECRET_PASSWORD, "remember": True},
            {"password": SECRET_PASSWORD},
        ]
        for path in ("/api/auth/register", "/api/auth/login"):
            for payload in raw:
                responses.append(anonymous.post(path, json=payload))
            responses.append(
                anonymous.post(
                    path,
                    content=f'{{"username": "sentinel", "password": "{SECRET_PASSWORD}"',
                    headers={"Content-Type": "application/json"},
                )
            )
        changes = [
            {"current_password": SECRET_PASSWORD, "new_password": {"x": SECRET_PASSWORD}},
            {"current_password": numeric, "new_password": SECRET_PASSWORD},
            {"current_password": SECRET_PASSWORD + "?", "new_password": SECRET_PASSWORD + "1"},
            {"current_password": SECRET_PASSWORD, "new_password": "short"},
            {"current_password": SECRET_PASSWORD, "new_password": SECRET_PASSWORD + "2"},
        ]
        for payload in changes:
            responses.append(anonymous.post("/api/account/password", json=payload))
    statuses = [response.status_code for response in responses]
    assert statuses[:7] == [201, 409, 422, 422, 422, 401, 200]
    assert set(statuses[7:-1]) == {422}
    assert statuses[-1] == 200
    for response in responses:
        text = response.text + json.dumps(dict(response.headers))
        assert SECRET_PASSWORD not in text, response.request.url
        assert str(numeric) not in text, response.request.url
    logged = "\n".join(
        record.getMessage() + json.dumps(record.__dict__, default=str) for record in caplog.records
    )
    assert SECRET_PASSWORD not in logged
    db.rollback()
    events = json.dumps(
        [event.model_dump(mode="json") for event in db.exec(select(AuditEvent)).all()]
    )
    assert SECRET_PASSWORD not in events
    assert "sentinel" not in events  # neither the username of a failed sign-in


# --- sessions ---------------------------------------------------------------------------------


def test_sign_out_ends_this_session_only(browser_factory: Callable[[], Browser]) -> None:
    laptop, phone = browser_factory(), browser_factory()
    laptop.register("helen")
    phone.sign_in("helen")
    response = laptop.post("/api/auth/logout")
    assert response.status_code == 200
    assert laptop.get("/api/me").json()["signed_in"] is False
    assert phone.get("/api/me").json()["signed_in"] is True


def test_sign_out_everywhere_ends_every_session(browser_factory: Callable[[], Browser]) -> None:
    laptop, phone = browser_factory(), browser_factory()
    laptop.register("ida")
    phone.sign_in("ida")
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


@pytest.mark.parametrize("path", ["/api/auth/logout", "/api/auth/logout-everywhere"])
def test_sign_out_after_an_idle_period_clears_the_cookies_without_renewing_them(
    alice: Browser, clock: Clock, path: str
) -> None:
    clock.offset = dt.timedelta(hours=1)  # the session is touched (renewed) by this request
    response = alice.post(path)
    assert response.status_code == 200
    session_cookies = set_cookie_headers(response.headers.multi_items(), "coverage_session")
    assert len(session_cookies) == 1  # only the clearing cookie, no renewal after it
    assert "max-age=0" in session_cookies[0].lower()
    csrf = set_cookie_headers(response.headers.multi_items(), "coverage_csrf")
    assert len(csrf) == 1
    assert "max-age=0" in csrf[0].lower()
    assert "coverage_session" not in alice.client.cookies
    assert alice.get("/api/me").json()["signed_in"] is False


def test_the_signed_out_csrf_cookie_is_kept_once_set(anonymous: Browser) -> None:
    first = anonymous.get("/api/me")
    token = anonymous.csrf
    assert token
    again = anonymous.get("/api/me")
    assert set_cookie_headers(again.headers.multi_items(), "coverage_csrf") == []
    assert anonymous.csrf == token
    assert first.json() == {"signed_in": False, "user": None}


def test_the_admin_role_is_the_accounts_flag(admin_browser: Browser, alice: Browser) -> None:
    assert admin_browser.get("/api/me").json()["user"]["is_admin"] is True
    assert alice.get("/api/me").json()["user"]["is_admin"] is False
    assert alice.get("/api/admin/users").json()["error"]["code"] == "admin_required"


def test_sign_in_needs_the_site_origin(anonymous: Browser) -> None:
    anonymous.ensure_csrf_cookie()
    response = anonymous.client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
        headers={"Origin": "https://evil.example", "X-CSRF-Token": anonymous.csrf},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_mismatch"


# --- review regressions ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "display_name",
    [chr(0xFDFA) * 300_000, (chr(0x0301) + "a") * 300_000],
    ids=["expanding", "combining"],
)
def test_a_very_long_display_name_gets_a_fast_422(anonymous: Browser, display_name: str) -> None:
    anonymous.ensure_csrf_cookie()
    body = {"username": "slow-name", "password": PASSWORD, "display_name": display_name}
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")  # under the 1 MiB limit
    assert len(payload) < 1024 * 1024
    started = time.perf_counter()
    response = anonymous.post(
        "/api/auth/register", content=payload, headers={"Content-Type": "application/json"}
    )
    elapsed = time.perf_counter() - started
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "display_name_invalid"
    assert elapsed < 2.0  # NFKC over the whole input took 17 s and more


def _between_check_and_session(monkeypatch: pytest.MonkeyPatch, action: Callable[[], None]) -> None:
    """Run `action` after sign-in has verified the password and before the session exists."""
    real = credentials.check_password  # what the route imported

    def checked(password: str | None, stored: str | None) -> bool:
        result = real(password, stored)
        if result:
            action()
        return result

    monkeypatch.setattr(auth_routes, "check_password", checked)


def test_a_sign_in_checked_before_an_operator_reset_gets_no_session(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
) -> None:
    def reset() -> None:
        manage.reset_password(context, "alice", generate=True, prompt=lambda message: "")

    _between_check_and_session(monkeypatch, reset)
    late = browser_factory()
    response = late.sign_in("alice")
    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "invalid_credentials"
    assert late.get("/api/me").json()["signed_in"] is False
    assert alice.get("/api/me").json()["signed_in"] is False  # ended by the reset
    db.rollback()
    assert db.exec(select(UserSession)).all() == []


def test_a_sign_in_checked_before_a_password_change_gets_no_session(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
) -> None:
    changed: list[int] = []

    def change() -> None:
        response = alice.post(
            "/api/account/password",
            json={"current_password": PASSWORD, "new_password": "a brand new password"},
        )
        changed.append(response.status_code)

    _between_check_and_session(monkeypatch, change)
    late = browser_factory()
    response = late.sign_in("alice")
    assert changed == [200]
    assert response.status_code == 401, response.text
    assert late.get("/api/me").json()["signed_in"] is False
    assert alice.get("/api/me").json()["signed_in"] is True  # the change kept its own session
    db.rollback()
    assert len(db.exec(select(UserSession)).all()) == 1


def test_a_password_change_checked_before_a_reset_is_refused(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = credentials.check_password  # what the route imported
    reset: list[str] = []

    def checked(password: str | None, stored: str | None) -> bool:
        result = real(password, stored)
        printed = manage.reset_password(context, "alice", generate=True, prompt=lambda m: "")
        reset.append(str(printed["password"]))
        return result

    monkeypatch.setattr(account_routes, "check_password", checked)
    response = alice.post(
        "/api/account/password",
        json={"current_password": PASSWORD, "new_password": "a brand new password"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "current_password_invalid"
    monkeypatch.undo()
    assert browser_factory().sign_in("alice", "a brand new password").status_code == 401
    assert browser_factory().sign_in("alice", reset[0]).status_code == 200  # the reset won


def _lock_waiters(context: ApiContext) -> int:
    with context.engine.connect() as connection:
        return int(
            connection.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            ).scalar_one()
        )


def test_sign_out_everywhere_during_a_sign_in_ends_the_new_session(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
) -> None:
    real = create_session  # what the route imported
    threads: list[threading.Thread] = []
    outcome: list[Any] = []
    waited: list[bool] = []

    def create_while_signing_out(session: Session, user_id: int, now: dt.datetime) -> IssuedSession:
        # The sign-in holds the account row here; sign-out everywhere must wait for it.
        thread = threading.Thread(
            target=lambda: outcome.append(alice.post("/api/auth/logout-everywhere"))
        )
        thread.start()
        threads.append(thread)
        deadline = time.monotonic() + 10
        while _lock_waiters(context) == 0 and time.monotonic() < deadline:
            time.sleep(0.02)
        waited.append(_lock_waiters(context) > 0)
        return real(session, user_id, now)

    monkeypatch.setattr(auth_routes, "create_session", create_while_signing_out)
    late = browser_factory()
    response = late.sign_in("alice")
    assert response.status_code == 200, response.text
    (thread,) = threads
    thread.join(timeout=30)
    assert waited == [True]  # sign-out everywhere waited for the account row
    (signed_out,) = outcome
    assert signed_out.status_code == 200, signed_out.text
    assert signed_out.json()["sessions_ended"] == 2  # alice's session and the new one
    assert late.get("/api/me").json()["signed_in"] is False
    db.rollback()
    assert db.exec(select(UserSession)).all() == []


def test_throttled_sign_ins_write_no_audit_rows(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    real_limits: ApiContext,
    clock: Clock,
    db: Session,
) -> None:
    now = clock()
    clock.offset = now.replace(minute=0, second=1, microsecond=0) - now
    browser = browser_factory()
    statuses = [browser.sign_in("alice", "a wrong password").status_code for _ in range(25)]
    assert statuses == [401] * 10 + [429] * 15
    db.rollback()
    failures = list_events(db, action=AuditAction.SIGN_IN_FAILED, limit=200).items
    assert len(failures) == 10
    assert {json.dumps(event.details) for event in failures} == {
        json.dumps({"reason": "invalid_credentials"})
    }

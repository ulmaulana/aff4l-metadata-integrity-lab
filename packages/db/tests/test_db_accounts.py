import datetime as dt
from collections.abc import Callable

import pytest
from sqlmodel import Session, select

from coverage_db import accounts
from coverage_db.audit import list_events, record_event
from coverage_db.enums import AuditAction, OAuthProvider, Role
from coverage_db.models import User, UserSession

pytestmark = pytest.mark.postgres

NOW = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)


def test_first_sign_in_creates_and_later_sign_ins_refresh(db: Session) -> None:
    first = accounts.upsert_oauth_user(
        db,
        provider=OAuthProvider.GITHUB,
        subject="100",
        display_name="Old name",
        email="old@example.test",
        role=Role.USER,
        now=NOW,
    )
    db.commit()
    again = accounts.upsert_oauth_user(
        db,
        provider=OAuthProvider.GITHUB,
        subject="100",
        display_name="New name",
        email=None,
        role=Role.ADMIN,
        now=NOW + dt.timedelta(days=1),
    )
    db.commit()
    assert again.id == first.id
    assert again.display_name == "New name"
    assert again.email is None
    assert again.role is Role.ADMIN
    assert again.created_at == NOW
    assert len(db.exec(select(User)).all()) == 1


def test_same_subject_on_another_provider_is_another_account(
    db: Session, make_user: Callable[[str], User]
) -> None:
    github = make_user("200")
    google = accounts.upsert_oauth_user(
        db,
        provider=OAuthProvider.GOOGLE,
        subject="200",
        display_name="Google account",
        email=None,
        role=Role.USER,
        now=NOW,
    )
    assert google.id != github.id


def test_account_marked_for_deletion_cannot_sign_in(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("300")
    issued = accounts.create_session(db, user.id, NOW)
    assert accounts.mark_for_deletion(db, user.id, NOW)
    db.commit()
    assert accounts.resolve_session(db, issued.token, NOW) is None
    with pytest.raises(accounts.AccountUnavailable):
        accounts.upsert_oauth_user(
            db,
            provider=OAuthProvider.GITHUB,
            subject="300",
            display_name="Back again",
            email=None,
            role=Role.USER,
            now=NOW,
        )
    assert accounts.accounts_marked_for_deletion(db) == [user.id]


def test_sessions_store_only_a_hash_and_expire_when_idle(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("400")
    issued = accounts.create_session(db, user.id, NOW)
    db.commit()
    stored = db.exec(select(UserSession)).one()
    assert stored.token_hash != issued.token
    assert issued.token not in stored.token_hash
    found = accounts.resolve_session(db, issued.token, NOW + dt.timedelta(days=13))
    assert found is not None
    assert found.user.id == user.id
    assert accounts.resolve_session(db, issued.token, NOW + dt.timedelta(days=14)) is None
    assert accounts.resolve_session(db, "not-a-token", NOW) is None


def test_touch_extends_the_idle_expiry_at_most_every_five_minutes(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("500")
    issued = accounts.create_session(db, user.id, NOW)
    assert not accounts.touch_session(db, issued.record, NOW + dt.timedelta(minutes=4))
    later = NOW + dt.timedelta(days=10)
    assert accounts.touch_session(db, issued.record, later)
    db.commit()
    assert accounts.resolve_session(db, issued.token, later + dt.timedelta(days=13)) is not None


def test_sign_out_everywhere_removes_every_session_of_one_account(
    db: Session, make_user: Callable[[str], User]
) -> None:
    alice, bob = make_user("600"), make_user("601")
    first = accounts.create_session(db, alice.id, NOW)
    accounts.create_session(db, alice.id, NOW)
    other = accounts.create_session(db, bob.id, NOW)
    assert accounts.revoke_user_sessions(db, alice.id) == 2
    db.commit()
    assert accounts.resolve_session(db, first.token, NOW) is None
    assert accounts.resolve_session(db, other.token, NOW) is not None
    accounts.revoke_session(db, other.token)
    assert accounts.resolve_session(db, other.token, NOW) is None


def test_oauth_state_is_single_use_bound_to_its_provider_and_short_lived(db: Session) -> None:
    state = accounts.create_oauth_state(
        db,
        provider=OAuthProvider.GITHUB,
        code_verifier="v" * 64,
        nonce="n" * 32,
        next_path="/runs",
        now=NOW,
    )
    assert (
        accounts.consume_oauth_state(db, provider=OAuthProvider.GOOGLE, state=state, now=NOW)
        is None
    )
    used = accounts.consume_oauth_state(db, provider=OAuthProvider.GITHUB, state=state, now=NOW)
    assert used is not None
    assert used.code_verifier == "v" * 64
    assert used.next_path == "/runs"
    assert (
        accounts.consume_oauth_state(db, provider=OAuthProvider.GITHUB, state=state, now=NOW)
        is None
    )
    late = accounts.create_oauth_state(
        db, provider=OAuthProvider.GITHUB, code_verifier="v", nonce="n", next_path="/", now=NOW
    )
    assert (
        accounts.consume_oauth_state(
            db, provider=OAuthProvider.GITHUB, state=late, now=NOW + dt.timedelta(minutes=11)
        )
        is None
    )


def test_suspension_is_recorded_and_lifted(db: Session, make_user: Callable[[str], User]) -> None:
    user = make_user("700")
    assert accounts.set_suspended(db, user.id, True, NOW)
    db.commit()
    db.refresh(user)
    assert user.suspended_at == NOW
    assert accounts.set_suspended(db, user.id, False, NOW)
    db.commit()
    db.refresh(user)
    assert user.suspended_at is None


def test_system_account_is_stable_and_not_counted(db: Session) -> None:
    first = accounts.ensure_system_user(db, NOW)
    second = accounts.ensure_system_user(db, NOW)
    assert first.id == second.id
    assert first.provider is OAuthProvider.SYSTEM
    assert accounts.count_users(db) == 0


def test_export_contains_own_rows_without_secrets(
    db: Session, make_user: Callable[[str], User]
) -> None:
    alice, bob = make_user("800"), make_user("801")
    accounts.create_session(db, alice.id, NOW)
    record_event(db, AuditAction.SIGN_IN, actor_id=alice.id, now=NOW)
    record_event(db, AuditAction.SIGN_IN, actor_id=bob.id, now=NOW)
    db.commit()
    exported = accounts.export_account(db, alice.id)
    assert exported["account"]["id"] == alice.id
    assert len(exported["sessions"]) == 1
    assert "token_hash" not in exported["sessions"][0]
    assert "csrf_token" not in exported["sessions"][0]
    assert [event["actor_id"] for event in exported["audit_events"]] == [alice.id]
    assert list_events(db, actor_id=bob.id).total == 1

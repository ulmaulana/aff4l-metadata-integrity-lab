import datetime as dt
from collections.abc import Callable

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import DataError, IntegrityError
from sqlmodel import Session, select

from coverage_db import accounts
from coverage_db.audit import list_events, record_event
from coverage_db.credentials import SYSTEM_USERNAME, hash_password
from coverage_db.enums import AuditAction
from coverage_db.models import User, UserSession

pytestmark = pytest.mark.postgres

NOW = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)
FIXTURE_HASH = (
    "$argon2id$v=19$m=19456,t=2,p=1$c2FsdHNhbHRzYWx0c2FsdA"
    "$aGFzaGhhc2hoYXNoaGFzaGhhc2hoYXNoaGFzaGhhc2g"
)
"""A well-formed PHC string (a fixture: no password produces it)."""


def test_a_username_belongs_to_one_account(db: Session) -> None:
    first = accounts.create_user(
        db, username="ada", display_name="Ada", password_hash=FIXTURE_HASH, now=NOW
    )
    db.commit()
    assert first is not None
    assert first.password_changed_at == NOW
    assert not first.is_admin
    assert not first.is_system
    again = accounts.create_user(
        db, username="ada", display_name="Another", password_hash=None, now=NOW
    )
    assert again is None
    assert accounts.get_user_by_username(db, "ada") == first
    assert accounts.get_user_by_username(db, "nobody") is None


@pytest.mark.parametrize("username", ["Ada", "ab", "-ada", "a" * 33, "ada lovelace"])
def test_the_database_refuses_usernames_outside_the_rules(db: Session, username: str) -> None:
    with pytest.raises((IntegrityError, DataError)):  # DataError: longer than the column
        accounts.create_user(db, username=username, display_name="x", password_hash=None, now=NOW)
        db.flush()
    db.rollback()


def test_a_system_account_can_never_hold_a_password(db: Session) -> None:
    system = accounts.ensure_system_user(db, NOW)
    db.commit()
    assert not accounts.set_password(db, system.id, FIXTURE_HASH, NOW)
    system.password_hash = FIXTURE_HASH
    db.add(system)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_passwords_are_set_and_upgraded_without_losing_a_concurrent_change(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("1")
    later = NOW + dt.timedelta(days=1)
    assert accounts.set_password(db, user.id, FIXTURE_HASH, later)
    db.commit()
    db.refresh(user)
    assert user.password_hash == FIXTURE_HASH
    assert user.password_changed_at == later
    newer = hash_password("a fixture password")
    assert accounts.upgrade_password_hash(db, user.id, FIXTURE_HASH, newer)
    assert not accounts.upgrade_password_hash(db, user.id, FIXTURE_HASH, FIXTURE_HASH)
    db.commit()
    db.refresh(user)
    assert user.password_hash == newer
    assert user.password_changed_at == later  # an upgrade is not a password change
    accounts.mark_for_deletion(db, user.id, later)
    db.commit()
    assert not accounts.set_password(db, user.id, newer, later)
    db.commit()
    db.refresh(user)
    assert user.password_hash == newer


def test_the_admin_role_is_granted_and_revoked_for_ordinary_accounts_only(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("2")

    def stored_role() -> bool:
        return bool(db.exec(select(User.is_admin).where(User.id == user.id)).one())

    assert accounts.set_admin(db, user.id, True)
    db.commit()
    assert stored_role()
    assert accounts.set_admin(db, user.id, False)
    db.commit()
    assert not stored_role()
    system = accounts.ensure_system_user(db, NOW)
    assert not accounts.set_admin(db, system.id, True)
    accounts.mark_for_deletion(db, user.id, NOW)
    assert not accounts.set_admin(db, user.id, True)


def test_account_marked_for_deletion_loses_its_sessions(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user = make_user("300")
    issued = accounts.create_session(db, user.id, NOW)
    assert accounts.mark_for_deletion(db, user.id, NOW)
    db.commit()
    assert accounts.resolve_session(db, issued.token, NOW) is None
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


def test_a_session_of_the_system_account_is_never_accepted(db: Session) -> None:
    system = accounts.ensure_system_user(db, NOW)
    issued = accounts.create_session(db, system.id, NOW)
    db.commit()
    assert accounts.resolve_session(db, issued.token, NOW) is None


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
    assert first.is_system
    assert first.username == SYSTEM_USERNAME
    assert first.password_hash is None
    assert accounts.count_users(db) == 0


def test_the_system_username_cannot_be_taken_over(db: Session) -> None:
    impostor = accounts.create_user(
        db, username=SYSTEM_USERNAME, display_name="Impostor", password_hash=None, now=NOW
    )
    db.commit()
    assert impostor is not None  # the API refuses the name; the table alone does not
    with pytest.raises(accounts.SystemAccountMissing):
        accounts.ensure_system_user(db, NOW)


def test_usernames_by_id_names_only_the_accounts_asked_for(
    db: Session, make_user: Callable[[str], User]
) -> None:
    alice, bob = make_user("800"), make_user("801")
    assert accounts.usernames_by_id(db, [alice.id, alice.id]) == {alice.id: "fixture-800"}
    assert accounts.usernames_by_id(db, []) == {}
    assert bob.id not in accounts.usernames_by_id(db, [alice.id])


def test_export_contains_own_rows_without_secrets(
    db: Session, make_user: Callable[[str], User]
) -> None:
    alice, bob = make_user("900"), make_user("901")
    accounts.set_password(db, alice.id, FIXTURE_HASH, NOW)
    accounts.create_session(db, alice.id, NOW)
    record_event(db, AuditAction.SIGN_IN, actor_id=alice.id, now=NOW)
    record_event(db, AuditAction.SIGN_IN, actor_id=bob.id, now=NOW)
    db.commit()
    exported = accounts.export_account(db, alice.id)
    assert exported["account"]["id"] == alice.id
    assert exported["account"]["username"] == "fixture-900"
    assert "password_hash" not in exported["account"]
    assert FIXTURE_HASH not in str(exported)
    assert len(exported["sessions"]) == 1
    assert "token_hash" not in exported["sessions"][0]
    assert "csrf_token" not in exported["sessions"][0]
    assert [event["actor_id"] for event in exported["audit_events"]] == [alice.id]
    assert list_events(db, actor_id=bob.id).total == 1


def test_an_account_keeps_only_its_ten_newest_sessions(
    db: Session, make_user: Callable[[str], User]
) -> None:
    user, other = make_user("cap"), make_user("other")
    kept_elsewhere = accounts.create_session(db, other.id, NOW)
    issued = [
        accounts.create_session(db, user.id, NOW + dt.timedelta(minutes=minute))
        for minute in range(12)
    ]
    db.commit()
    later = NOW + dt.timedelta(hours=1)
    alive = [accounts.resolve_session(db, item.token, later) is not None for item in issued]
    assert alive == [False, False] + [True] * accounts.MAX_SESSIONS_PER_ACCOUNT
    assert accounts.resolve_session(db, kept_elsewhere.token, later) is not None
    count = db.exec(select(UserSession).where(UserSession.user_id == user.id)).all()
    assert len(count) == accounts.MAX_SESSIONS_PER_ACCOUNT


def test_lock_user_reloads_the_row_it_locks(
    db: Session, engine: Engine, make_user: Callable[[str], User]
) -> None:
    user = make_user("reload")
    assert user.password_hash is None
    with Session(engine) as other:  # another connection changes the row meanwhile
        accounts.set_password(other, user.id, FIXTURE_HASH, NOW)
        other.commit()
    locked = accounts.lock_user(db, user.id)
    assert locked is user
    assert locked.password_hash == FIXTURE_HASH
    db.rollback()

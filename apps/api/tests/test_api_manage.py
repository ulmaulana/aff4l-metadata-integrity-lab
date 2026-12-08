"""The operator's commands: `manage set-admin`, `reset-password` (ADR 0007) and `reset-db`."""

import dataclasses
import datetime as dt
import json
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlmodel import Session, select

from coverage_api import manage
from coverage_api.context import ApiContext
from coverage_api.testing import PASSWORD, Browser
from coverage_db.accounts import (
    create_user,
    ensure_system_user,
    mark_for_deletion,
    set_admin,
    set_password,
)
from coverage_db.audit import list_events
from coverage_db.enums import AuditAction
from coverage_db.models import User
from coverage_db.storage import FileKind, LocalObjectStore, ledger_key, new_key

pytestmark = pytest.mark.postgres

NEW_PASSWORD = "an operator's new password"  # a fixture, not a secret
NOW = dt.datetime(2026, 11, 29, 9, 0, 0, tzinfo=dt.UTC)


def run_command(
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    prompt: Callable[[str], str] | None = None,
) -> tuple[int, dict[str, Any]]:
    def refuse_prompt(message: str) -> str:
        raise AssertionError("the command must not ask for a password here")

    status = manage.run(manage._parser().parse_args(argv), context, prompt=prompt or refuse_prompt)
    (line,) = capsys.readouterr().out.splitlines()
    return status, json.loads(line)


def answers(*values: str) -> Callable[[str], str]:
    """A prompt that answers with the given values in order (getpass in a terminal)."""
    queue = list(values)
    return lambda message: queue.pop(0)


def test_set_admin_grants_and_revokes_the_role(
    alice: Browser, context: ApiContext, capsys: pytest.CaptureFixture[str], db: Session
) -> None:
    assert alice.get("/api/admin/users").status_code == 403
    status, printed = run_command(context, capsys, ["set-admin", "ALICE"])
    assert status == 0
    assert printed == {"command": "set-admin", "username": "alice", "is_admin": True}
    assert alice.get("/api/me").json()["user"]["is_admin"] is True
    assert alice.get("/api/admin/users").status_code == 200
    status, printed = run_command(context, capsys, ["set-admin", "alice", "--revoke"])
    assert status == 0
    assert printed["is_admin"] is False
    assert alice.get("/api/admin/users").json()["error"]["code"] == "admin_required"
    db.rollback()
    for action in (AuditAction.ADMIN_GRANT, AuditAction.ADMIN_REVOKE):
        (event,) = list_events(db, action=action).items
        assert event.actor_id is None  # the operator, not an account
        assert event.target_type == "user"


@pytest.mark.parametrize("command", [["set-admin"], ["reset-password", "--generate"]])
def test_the_account_commands_refuse_unknown_system_and_deleted_accounts(
    command: list[str],
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    ensure_system_user(db, NOW)
    db.commit()
    leaving = browser_factory()
    assert leaving.register("leaving").status_code == 201
    assert leaving.delete("/api/account").status_code == 200
    for username, code in (
        ("nobody-here", "account_not_found"),
        ("not a name!", "account_not_found"),
        ("leaving", "account_not_found"),
        ("demo", "system_account"),
    ):
        status, printed = run_command(context, capsys, [command[0], username, *command[1:]])
        assert status == 1
        assert printed["command"] == command[0]
        assert printed["error"] == code
    db.rollback()
    assert db.exec(select(User).where(User.is_admin)).all() == []


def test_reset_password_asks_twice_and_ends_every_session(
    alice: Browser,
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    asked: list[str] = []

    def prompt(message: str) -> str:
        asked.append(message)
        return NEW_PASSWORD

    status, printed = run_command(context, capsys, ["reset-password", "alice"], prompt)
    assert status == 0
    assert printed == {"command": "reset-password", "username": "alice", "sessions_ended": 1}
    assert len(asked) == 2
    assert NEW_PASSWORD not in json.dumps(printed)
    assert alice.get("/api/me").json()["signed_in"] is False
    assert browser_factory().sign_in("alice").status_code == 401
    assert browser_factory().sign_in("alice", NEW_PASSWORD).status_code == 200
    db.rollback()
    (event,) = list_events(db, action=AuditAction.PASSWORD_RESET).items
    assert event.details == {"sessions": 1}
    assert NEW_PASSWORD not in json.dumps(event.details)


@pytest.mark.parametrize(
    ("first", "second", "code"),
    [
        (NEW_PASSWORD, NEW_PASSWORD + "x", "passwords_differ"),
        ("too short", "too short", "password_too_short"),
        ("ALICE-LONGNAME", "ALICE-LONGNAME", "password_matches_username"),
    ],
)
def test_reset_password_refuses_a_mistyped_or_weak_password_and_changes_nothing(
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    first: str,
    second: str,
    code: str,
) -> None:
    owner = browser_factory()
    assert owner.register("alice-longname").status_code == 201
    status, printed = run_command(
        context, capsys, ["reset-password", "alice-longname"], answers(first, second)
    )
    assert status == 1
    assert printed["error"] == code
    assert first not in json.dumps(printed)
    assert owner.get("/api/me").json()["signed_in"] is True
    assert browser_factory().sign_in("alice-longname").status_code == 200


def test_a_generated_password_is_printed_once_and_lets_a_migrated_account_sign_in(
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    # An account as migration 0004 leaves a former GitHub sign-in: no password.
    create_user(db, username="github-4242", display_name="Migrated", password_hash=None, now=NOW)
    db.commit()
    assert browser_factory().sign_in("github-4242", "anything at all").status_code == 401
    status, printed = run_command(context, capsys, ["reset-password", "github-4242", "--generate"])
    assert status == 0
    generated = printed["password"]
    assert isinstance(generated, str)
    assert len(generated) == 24
    assert printed["sessions_ended"] == 0
    signed_in = browser_factory().sign_in("github-4242", generated)
    assert signed_in.status_code == 200
    assert signed_in.json()["user"]["display_name"] == "Migrated"
    db.rollback()
    stored = db.exec(select(User).where(User.username == "github-4242")).one()
    assert stored.password_hash is not None
    assert generated not in stored.password_hash
    assert stored.password_changed_at is not None


def test_a_password_is_never_accepted_on_the_command_line() -> None:
    parser = manage._parser()
    for argv in (
        ["reset-password", "alice", PASSWORD],
        ["reset-password", "alice", "--password", PASSWORD],
        ["set-admin", "alice", PASSWORD],
    ):
        with pytest.raises(SystemExit):
            parser.parse_args(argv)


def test_set_admin_reports_an_account_deleted_meanwhile_and_records_nothing(
    alice: Browser,
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = set_admin  # what the command imported

    def deleted_first(session: Session, user_id: int, is_admin: bool) -> bool:
        with Session(context.engine) as other:  # the account is deleted between lookup and update
            mark_for_deletion(other, user_id, NOW)
            other.commit()
        return real(session, user_id, is_admin)

    monkeypatch.setattr(manage, "set_admin", deleted_first)
    status, printed = run_command(context, capsys, ["set-admin", "alice"])
    assert status == 1
    assert printed["command"] == "set-admin"
    assert printed["error"] == "account_not_found"
    db.rollback()
    assert list_events(db, action=AuditAction.ADMIN_GRANT).total == 0
    assert not db.exec(select(User).where(User.username == "alice")).one().is_admin


@pytest.mark.parametrize("generate", [True, False])
def test_reset_password_reports_an_account_deleted_meanwhile_and_changes_nothing(
    alice: Browser,
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    generate: bool,
) -> None:
    before = db.exec(select(User).where(User.username == "alice")).one()
    hash_before, changed_before = before.password_hash, before.password_changed_at
    db.rollback()
    real = set_password  # what the command imported

    def deleted_first(session: Session, user_id: int, password_hash: str, now: dt.datetime) -> bool:
        with Session(context.engine) as other:  # deleted while the operator typed
            mark_for_deletion(other, user_id, NOW)
            other.commit()
        return real(session, user_id, password_hash, now)

    monkeypatch.setattr(manage, "set_password", deleted_first)
    argv = ["reset-password", "alice", *(["--generate"] if generate else [])]
    status, printed = run_command(
        context, capsys, argv, None if generate else answers(NEW_PASSWORD, NEW_PASSWORD)
    )
    assert status == 1
    assert printed == {
        "command": "reset-password",
        "error": "account_not_found",
        "message": printed["message"],
    }
    assert "password" not in printed
    assert NEW_PASSWORD not in json.dumps(printed)
    db.rollback()
    assert list_events(db, action=AuditAction.PASSWORD_RESET).total == 0
    after = db.exec(select(User).where(User.username == "alice")).one()
    assert after.password_hash == hash_before
    assert after.password_changed_at == changed_before


def run_reset(
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    typed: list[str] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Run `reset-db`; `typed` are the answers given to the confirmation prompt."""
    answered = list(typed or [])

    def confirm(message: str) -> str:
        assert "RESET" in message
        return answered.pop(0)

    status = manage.run(manage._parser().parse_args(["reset-db", *argv]), context, confirm=confirm)
    (line,) = capsys.readouterr().out.splitlines()
    return status, json.loads(line)


def row_count(db: Session, table: str) -> int:
    db.rollback()
    statement = text(f'SELECT count(*) FROM "{table}"')  # noqa: S608 (fixed table names)
    return int(db.connection().execute(statement).scalar_one())


def test_reset_db_parses_its_options() -> None:
    parsed = manage._parser().parse_args(["reset-db", "--keep-users", "--seed-demo", "--yes"])
    assert (parsed.keep_users, parsed.seed_demo, parsed.yes) == (True, True, True)
    plain = manage._parser().parse_args(["reset-db"])
    assert (plain.keep_users, plain.seed_demo, plain.yes) == (False, False, False)


def test_reset_db_asks_for_confirmation_and_changes_nothing_without_it(
    alice: Browser,
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    status, printed = run_reset(context, capsys, [], typed=["no"])
    assert status == 1
    assert printed["error"] == "not_confirmed"
    assert row_count(db, "user") == 1
    assert row_count(db, "session") == 1


def test_reset_db_without_a_terminal_to_answer_changes_nothing(
    alice: Browser,
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    def no_terminal(message: str) -> str:
        raise EOFError

    arguments = manage._parser().parse_args(["reset-db"])
    status = manage.run(arguments, context, confirm=no_terminal)
    (line,) = capsys.readouterr().out.splitlines()
    assert status == 1
    assert json.loads(line)["error"] == "not_confirmed"
    assert row_count(db, "user") == 1
    assert row_count(db, "session") == 1


def test_reset_db_empties_everything_after_confirmation(
    alice: Browser,
    context: ApiContext,
    store: LocalObjectStore,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    store.put(new_key(1, FileKind.CONTAINER), b"fixture", "application/octet-stream")
    store.put(ledger_key("b" * 64), b"{}", "application/json")
    status, printed = run_reset(context, capsys, [], typed=["RESET"])
    assert status == 0
    assert printed["command"] == "reset-db"
    assert printed["kept_users"] is False
    assert printed["objects_removed"] == 1
    assert printed["ledger_entries_removed"] == 1
    assert row_count(db, "user") == 0
    assert row_count(db, "session") == 0
    assert row_count(db, "alembic_version") == 1
    assert list(store.root.iterdir()) == []
    assert "alice" not in json.dumps(printed)


def test_reset_db_with_yes_and_keep_users_keeps_the_accounts_and_ends_sessions(
    alice: Browser,
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
    db: Session,
) -> None:
    assert alice.get("/api/me").json()["user"]["username"] == "alice"
    status, printed = run_reset(context, capsys, ["--yes", "--keep-users"])
    assert status == 0
    assert printed["kept_users"] is True
    assert row_count(db, "user") == 1
    assert row_count(db, "session") == 0
    assert alice.get("/api/me").json()["user"] is None  # the session ended


def test_reset_db_can_build_the_demonstration_run_set_again(
    context: ApiContext, capsys: pytest.CaptureFixture[str], db: Session
) -> None:
    status, printed = run_reset(context, capsys, ["--yes", "--seed-demo"])
    assert status == 0
    assert printed["demo"]["run_set_id"] >= 1
    assert row_count(db, "run_set") == 1


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://lab:not-a-secret@db.example.test:6543/lab",
        "postgresql+psycopg://lab:not-a-secret@localhost:5432/lab?host=db.example.test",
    ],
)
def test_reset_db_refuses_a_remote_database_before_touching_anything(
    url: str, context: ApiContext, store: LocalObjectStore, capsys: pytest.CaptureFixture[str]
) -> None:
    store.put(new_key(1, FileKind.CONTAINER), b"fixture", "application/octet-stream")
    remote = dataclasses.replace(context, engine=create_engine(url))
    status, printed = run_reset(remote, capsys, ["--yes"])
    assert status == 1
    assert printed["error"] == "not_local"
    assert "not-a-secret" not in json.dumps(printed)
    assert "example.test" not in json.dumps(printed)
    assert len(list(store.list_objects())) == 1

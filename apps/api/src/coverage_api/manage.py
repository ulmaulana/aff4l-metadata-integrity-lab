"""Management commands: `python -m coverage_api.manage <command>`.

- `process-loop [--interval SECONDS] [--once]`: process queued runs again and
  again with the batch function pg_cron calls in production (local use, the
  Windows presentation). Ctrl+C stops it.
- `maintenance`: every maintenance step once (what pg_cron runs hourly).
- `seed-demo [--keep-previous]`: build the public demonstration run set from
  the bundled sample files (one detached CMS and one raw-signature container),
  with every profile, M1 to M12 and every verifier, and queue its runs. The
  previous demonstration run set and its containers are removed first.
- `purge-deleted-accounts`: remove accounts marked for deletion, and accounts
  the erasure ledger lists (after a restore).
- `set-admin <username> [--revoke]`: grant (or revoke) the admin role. This is
  the only way an account becomes admin (ADR 0007).
- `reset-password <username> [--generate]`: set a new password for an
  account, for a forgotten password or an account migrated from OAuth
  sign-in. It asks for the password twice without echoing it; `--generate`
  instead makes a random one and prints it once. Every session of the
  account ends. A password is never accepted as a command-line argument.
- `reset-db [--keep-users] [--seed-demo] [--yes]`: empty every table of the
  lab's schema and the queue, restart the identities and remove the stored
  container files, keeping the schema and the migration state. `--keep-users`
  keeps the accounts (sessions end). It asks you to type RESET unless `--yes`
  is given, and refuses a database or storage that is not local (local
  development and the Windows presentation only).

Each command prints one JSON object; a refused command prints one with an
`error` code and exits with status 1. Settings come from COVERAGE_* variables.
"""

import argparse
import getpass
import json
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import Any

from sqlmodel import Session

from coverage_api.context import ApiContext
from coverage_api.logs import configure_logging
from coverage_api.processing import run_batch
from coverage_core.builder import BuildOptions, SignatureOptions, sample_files
from coverage_core.mutations import MutationId
from coverage_core.profile import ALL_PROFILES
from coverage_core.spec import SignatureForm
from coverage_db.accounts import (
    ensure_system_user,
    get_user_by_username,
    revoke_user_sessions,
    set_admin,
    set_password,
)
from coverage_db.audit import record_event
from coverage_db.containers import delete_container
from coverage_db.credentials import (
    CredentialError,
    canonical_username,
    generate_password,
    hash_password,
    new_password,
)
from coverage_db.enums import AuditAction
from coverage_db.maintenance import purge_deleted_accounts, run_maintenance
from coverage_db.operations import RunSetRequest, build_and_store, create_run_set
from coverage_db.reset import ResetRefused, reset_database
from coverage_db.settings import get_api_settings
from coverage_db.sharing import delete_run_set, demo_run_sets
from coverage_db.storage import LocalObjectStore, unit_of_work

DEMO_NAME = "Demonstration: bundled sample files"

Prompt = Callable[[str], str]
"""Reads a password without echoing it (getpass.getpass)."""

RESET_CONFIRMATION = "RESET"


class CommandRefused(Exception):
    """A management command that cannot be carried out; `code` is printed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def seed_demo(context: ApiContext, *, keep_previous: bool = False) -> dict[str, Any]:
    """Build and queue the demonstration run set (F11); returns its id and run count."""
    now = context.now()
    with Session(context.engine, expire_on_commit=False) as db:
        system = ensure_system_user(db, now)
        db.commit()
        removed = 0
        if not keep_previous:
            for previous in demo_run_sets(db):
                with unit_of_work(db, context.store) as files:
                    for source in previous.plan.get("sources", []):
                        delete_container(db, files, system.id, int(source["container_id"]))
                    delete_run_set(db, files, system.id, previous.id)
                removed += 1
        with unit_of_work(db, context.store) as files:
            sources = {
                form: build_and_store(
                    db,
                    files,
                    owner_id=system.id,
                    options=BuildOptions(
                        files=sample_files(), signature=SignatureOptions(form), created=now
                    ),
                    display_name=f"Demonstration container ({form.label})",
                    now=now,
                    quota=None,
                )
                for form in SignatureForm
            }
            created = create_run_set(
                db,
                files,
                context.deferrer,
                owner_id=system.id,
                request=RunSetRequest(
                    name=DEMO_NAME,
                    sources=sources,
                    profiles=ALL_PROFILES,
                    mutations=tuple(MutationId),
                    adapters=list(context.adapters().values()),
                ),
                now=now,
                quota=None,
                is_demo=True,
            )
        return {
            "run_set_id": created.run_set.id,
            "runs": len(created.runs),
            "skipped": len(created.skipped),
            "previous_removed": removed,
        }


def _account(db: Session, given: str) -> tuple[int, str]:
    """The id and username of an ordinary account that is not being deleted."""
    username = canonical_username(given)
    user = None if username is None else get_user_by_username(db, username)
    if user is None or user.deleted_at is not None:
        raise CommandRefused("account_not_found", "No account has this username.")
    if user.is_system:
        raise CommandRefused(
            "system_account", "The system account has no password and holds no role."
        )
    return user.id, user.username


def set_admin_role(context: ApiContext, given: str, *, revoke: bool) -> dict[str, Any]:
    """Grant or revoke the admin role of one account."""
    with Session(context.engine, expire_on_commit=False) as db:
        user_id, username = _account(db, given)
        if not set_admin(db, user_id, not revoke):  # marked for deletion meanwhile
            db.rollback()
            raise CommandRefused("account_not_found", "No account has this username.")
        record_event(
            db,
            AuditAction.ADMIN_REVOKE if revoke else AuditAction.ADMIN_GRANT,
            actor_id=None,
            now=context.now(),
            target_type="user",
            target_id=user_id,
        )
        db.commit()
    return {"username": username, "is_admin": not revoke}


def _prompted_password(prompt: Prompt, username: str) -> str:
    first = prompt("New password: ")
    if prompt("Repeat the new password: ") != first:
        raise CommandRefused("passwords_differ", "The two passwords differ; nothing changed.")
    try:
        return new_password(first, username)
    except CredentialError as error:
        raise CommandRefused(
            error.problem.value,
            "The password breaks the rules (10 to 128 characters, not the username); "
            "nothing changed.",
        ) from None


def reset_password(
    context: ApiContext, given: str, *, generate: bool, prompt: Prompt
) -> dict[str, Any]:
    """Set a new password for one account and end all of its sessions."""
    with Session(context.engine, expire_on_commit=False) as db:
        user_id, username = _account(db, given)
        db.rollback()  # no transaction stays open while the operator types
        generated = None
        if generate:
            while generated is None or generated.casefold() == username:
                generated = generate_password()
            password = new_password(generated, username)
        else:
            password = _prompted_password(prompt, username)
        now = context.now()
        if not set_password(db, user_id, hash_password(password), now):  # deleted meanwhile
            db.rollback()
            raise CommandRefused("account_not_found", "No account has this username.")
        ended = revoke_user_sessions(db, user_id)
        record_event(
            db,
            AuditAction.PASSWORD_RESET,
            actor_id=None,
            now=now,
            target_type="user",
            target_id=user_id,
            details={"sessions": ended},
        )
        db.commit()
    result: dict[str, Any] = {"username": username, "sessions_ended": ended}
    if generated is not None:
        result["password"] = generated  # shown this once; it is stored only as a hash
    return result


def reset_db(
    context: ApiContext, *, keep_users: bool, seed: bool, confirm: Prompt | None
) -> dict[str, Any]:
    """Empty the local database and storage; `confirm` is None when `--yes` was given."""
    if confirm is not None:
        kept = "accounts are kept" if keep_users else "accounts are removed too"
        try:
            answer = confirm(
                f"This empties the lab database and its stored files ({kept}).\n"
                f"Type {RESET_CONFIRMATION} to continue: "
            )
        except EOFError:  # no terminal to answer from: never a yes
            answer = ""
        if answer.strip() != RESET_CONFIRMATION:
            raise CommandRefused("not_confirmed", "Nothing was changed.")
    try:
        report = reset_database(context.engine, context.store, keep_users=keep_users)
    except ResetRefused as refused:
        raise CommandRefused(refused.code, str(refused)) from None
    result = asdict(report)
    if seed:
        result["demo"] = seed_demo(context)
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m coverage_api.manage")
    commands = parser.add_subparsers(dest="command", required=True)
    loop = commands.add_parser("process-loop", help="process queued runs repeatedly")
    loop.add_argument("--interval", type=float, default=5.0, help="seconds between idle batches")
    loop.add_argument("--once", action="store_true", help="process one batch and stop")
    commands.add_parser("maintenance", help="run every maintenance step once")
    seed = commands.add_parser("seed-demo", help="build and queue the demonstration run set")
    seed.add_argument("--keep-previous", action="store_true")
    commands.add_parser("purge-deleted-accounts", help="remove accounts marked for deletion")
    admin = commands.add_parser("set-admin", help="grant or revoke the admin role")
    admin.add_argument("username")
    admin.add_argument("--revoke", action="store_true", help="revoke the role instead")
    reset = commands.add_parser(
        "reset-password", help="set a new password (asked for twice, never an argument)"
    )
    reset.add_argument("username")
    reset.add_argument(
        "--generate", action="store_true", help="make a random password and print it once"
    )
    wipe = commands.add_parser(
        "reset-db",
        help="empty the local database and stored files (local targets only)",
    )
    wipe.add_argument(
        "--keep-users", action="store_true", help="keep the accounts; sessions are removed"
    )
    wipe.add_argument(
        "--seed-demo",
        action="store_true",
        help="build the demonstration run set again right after the reset",
    )
    wipe.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    return parser


def _print(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, default=str) + "\n")
    sys.stdout.flush()


def run(
    arguments: argparse.Namespace,
    context: ApiContext,
    *,
    prompt: Prompt = getpass.getpass,
    confirm: Prompt = input,
) -> int:
    if isinstance(context.store, LocalObjectStore):
        context.store.ensure_root()
    if arguments.command == "reset-db":
        return _run_reset(arguments, context, confirm)
    if arguments.command in {"set-admin", "reset-password"}:
        return _run_account_command(arguments, context, prompt)
    budget = context.settings.process_budget_seconds
    if arguments.command == "process-loop":
        while True:
            report = run_batch(context, budget_seconds=budget)
            _print({"command": "process-loop", **asdict(report)})
            if arguments.once:
                return 0
            if report.executed == 0:
                time.sleep(arguments.interval)
    if arguments.command == "maintenance":
        with Session(context.engine, expire_on_commit=False) as db:
            maintenance = run_maintenance(db, context.store, context.now(), context.ledger_key)
        _print({"command": "maintenance", **asdict(maintenance)})
        return 0
    if arguments.command == "seed-demo":
        _print(
            {"command": "seed-demo", **seed_demo(context, keep_previous=arguments.keep_previous)}
        )
        return 0
    with Session(context.engine, expire_on_commit=False) as db:
        removed = purge_deleted_accounts(db, context.store, context.now(), context.ledger_key)
    _print({"command": "purge-deleted-accounts", "removed": removed})
    return 0


def _run_reset(arguments: argparse.Namespace, context: ApiContext, confirm: Prompt) -> int:
    try:
        result = reset_db(
            context,
            keep_users=arguments.keep_users,
            seed=arguments.seed_demo,
            confirm=None if arguments.yes else confirm,
        )
    except CommandRefused as refused:
        _print({"command": "reset-db", "error": refused.code, "message": refused.message})
        return 1
    _print({"command": "reset-db", **result})
    return 0


def _run_account_command(arguments: argparse.Namespace, context: ApiContext, prompt: Prompt) -> int:
    try:
        if arguments.command == "set-admin":
            result = set_admin_role(context, arguments.username, revoke=arguments.revoke)
        else:
            result = reset_password(
                context, arguments.username, generate=arguments.generate, prompt=prompt
            )
    except CommandRefused as refused:
        _print({"command": arguments.command, "error": refused.code, "message": refused.message})
        return 1
    _print({"command": arguments.command, **result})
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    settings = get_api_settings()
    configure_logging(settings.log_level)
    context = ApiContext.from_settings(settings)
    try:
        return run(arguments, context)
    except KeyboardInterrupt:
        return 130
    finally:
        context.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

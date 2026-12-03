"""Management commands for AFF4-L Coverage Lab.

Run as `python -m coverage_api.manage <command>`:

- `process-loop`: runs the same batch processor that `pg_cron` triggers in
  production (`POST /api/internal/process`), in a loop for local development
  and the Windows presentation (`docs/operations/windows-demo.md`).
- `seed-demo`: builds the public demonstration run set (PRD F11) from the
  bundled sample files and executes its reference verifier runs. Idempotent
  unless `--rebuild` is passed.
- `maintenance`: runs retention, deleted-account purge, session expiry and
  orphan sweep (same as `POST /api/internal/maintenance`).
- `purge-deleted-accounts`: applies the erasure ledger and removes accounts
  marked for deletion, for use right after restoring a database dump
  (`docs/operations/backup-and-restore.md`).
- `reset-db`: empties application tables, queue tables and stored files while
  keeping the migrated schema, for resetting a local or test environment to an
  empty state before a demonstration (`docs/operations/windows-demo.md`).
"""

import argparse
import datetime as dt
import json
import logging
import sys
import time
from collections.abc import Sequence

from sqlmodel import Session

from coverage_api.context import ApiContext
from coverage_api.logs import configure_logging
from coverage_api.processing import BatchReport, RunProcessor, process_batch
from coverage_core.builder import BuildOptions, SignatureOptions, sample_files
from coverage_core.mutations import MutationId
from coverage_core.pki import KeyType
from coverage_core.profile import ALL_PROFILES
from coverage_core.spec import SignatureForm
from coverage_db.accounts import (
    ensure_system_user,
    get_user_by_username,
    set_user_admin,
    set_user_password,
)
from coverage_db.audit import record_event
from coverage_db.credentials import canonical_username, generate_password, hash_password
from coverage_db.enums import AuditAction
from coverage_db.maintenance import (
    MaintenanceReport,
    ResetReport,
    purge_deleted_accounts,
    reset_database,
    run_maintenance,
)
from coverage_db.operations import RunSetRequest, build_and_store, create_run_set
from coverage_db.queue import queue_for
from coverage_db.settings import get_api_settings
from coverage_db.sharing import latest_demo_run_set
from coverage_db.storage import LocalObjectStore, unit_of_work

logger = logging.getLogger("coverage_api.manage")

DEMO_CREATED = dt.datetime(2026, 11, 27, 0, 0, 0, tzinfo=dt.UTC)
DEMO_RUN_SET_NAME = "Demonstration run set"


def _ensure_storage(context: ApiContext) -> None:
    if isinstance(context.store, LocalObjectStore):
        context.store.ensure_root()


def process_once(
    context: ApiContext,
    *,
    budget_seconds: float | None = None,
    queues: list[str] | None = None,
) -> BatchReport:
    """Process one batch of queued runs."""
    processor = RunProcessor(
        engine=context.engine,
        store=context.store,
        deferrer=context.deferrer,
        adapters=context.adapters(),
        clock=context.clock,
    )
    return process_batch(
        processor,
        context.queue_app_factory(),
        budget_seconds=budget_seconds or context.settings.process_budget_seconds,
        queues=queues,
    )


def process_loop(
    context: ApiContext,
    *,
    interval_seconds: float = 2.0,
    budget_seconds: float | None = None,
    max_iterations: int | None = None,
) -> int:
    """Repeatedly process queued runs until interrupted (or `max_iterations` is reached)."""
    _ensure_storage(context)
    iterations = 0
    logger.info("process_loop_started", extra={"interval_seconds": interval_seconds})
    try:
        while max_iterations is None or iterations < max_iterations:
            report = process_once(context, budget_seconds=budget_seconds)
            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                break
            if report.executed == 0 and report.queued_remaining == 0:
                time.sleep(interval_seconds)
    except KeyboardInterrupt:
        logger.info("process_loop_stopped", extra={"iterations": iterations})
    return iterations


def seed_demo(context: ApiContext, *, rebuild: bool = False) -> tuple[int, bool]:
    """Ensure the public demonstration run set exists and its automated runs have finished."""
    _ensure_storage(context)
    now = context.now()
    with Session(context.engine, expire_on_commit=False) as session:
        existing = latest_demo_run_set(session)
        if existing is not None and not rebuild:
            run_set_id = existing.id
            created_new = False
        else:
            system = ensure_system_user(session, now)
            session.commit()
            with unit_of_work(session, context.store) as files:
                cms = build_and_store(
                    session,
                    files,
                    owner_id=system.id,
                    options=BuildOptions(
                        files=sample_files(),
                        secondary=True,
                        signature=SignatureOptions(SignatureForm.CMS, key_type=KeyType.ECDSA_P256),
                        created=DEMO_CREATED,
                        seed="demo-cms",
                    ),
                    display_name="Demonstration reference (CMS)",
                    now=now,
                    quota=None,
                )
                raw = build_and_store(
                    session,
                    files,
                    owner_id=system.id,
                    options=BuildOptions(
                        files=sample_files(),
                        secondary=True,
                        signature=SignatureOptions(SignatureForm.RAW, key_type=KeyType.ECDSA_P256),
                        created=DEMO_CREATED,
                        seed="demo-raw",
                    ),
                    display_name="Demonstration reference (Raw)",
                    now=now,
                    quota=None,
                )
                created = create_run_set(
                    session,
                    files,
                    context.deferrer,
                    owner_id=system.id,
                    request=RunSetRequest(
                        name=DEMO_RUN_SET_NAME,
                        sources={SignatureForm.CMS: cms, SignatureForm.RAW: raw},
                        profiles=ALL_PROFILES,
                        mutations=tuple(MutationId),
                        adapters=list(context.adapters().values()),
                    ),
                    now=now,
                    quota=None,
                    is_demo=True,
                )
                run_set_id = created.run_set.id
                created_new = True
    # Drain every queued run of the demonstration run set so the matrix is ready immediately.
    queue = queue_for(run_set_id)
    while True:
        report = process_once(context, queues=[queue])
        if report.queued_remaining == 0 or (report.executed == 0 and report.deferred_busy == 0):
            break
    logger.info(
        "seed_demo_completed",
        extra={"run_set_id": run_set_id, "created_new": created_new},
    )
    return run_set_id, created_new


def run_maintenance_command(context: ApiContext) -> MaintenanceReport:
    _ensure_storage(context)
    with Session(context.engine, expire_on_commit=False) as session:
        return run_maintenance(session, context.store, context.now())


def purge_deleted_accounts_command(context: ApiContext) -> int:
    _ensure_storage(context)
    with Session(context.engine, expire_on_commit=False) as session:
        return purge_deleted_accounts(session, context.store, context.now())


def reset_db_command(
    context: ApiContext, *, keep_users: bool = False, seed_demo_after: bool = False
) -> tuple[ResetReport, int | None]:
    """Empty the database and stored objects, optionally rebuilding the demo run set."""
    _ensure_storage(context)
    report = reset_database(context.engine, context.store, keep_users=keep_users)
    demo_run_set_id: int | None = None
    if seed_demo_after:
        demo_run_set_id, _ = seed_demo(context)
    logger.info(
        "reset_db_completed",
        extra={
            "tables_cleared": report.tables_cleared,
            "objects_removed": report.objects_removed,
            "ledger_entries_removed": report.ledger_entries_removed,
            "kept_users": report.kept_users,
            "demo_run_set_id": demo_run_set_id,
        },
    )
    return report, demo_run_set_id


def set_admin_command(context: ApiContext, raw_username: str, *, revoke: bool = False) -> bool:
    username = canonical_username(raw_username)
    if username is None:
        return False
    now = context.now()
    with Session(context.engine, expire_on_commit=False) as session:
        user = set_user_admin(session, username, is_admin=not revoke)
        if user is None:
            return False
        record_event(
            session,
            AuditAction.ADMIN_ROLE_CHANGE,
            actor_id=None,
            now=now,
            target_type="user",
            target_id=user.id,
            details={"is_admin": not revoke},
        )
        session.commit()
    return True


def reset_password_command(context: ApiContext, raw_username: str) -> str | None:
    username = canonical_username(raw_username)
    if username is None:
        return None
    now = context.now()
    password = generate_password()
    with Session(context.engine, expire_on_commit=False) as session:
        user = get_user_by_username(session, username)
        if user is None or user.deleted_at is not None:
            return None
        set_user_password(session, user.id, hash_password(password), now)
        record_event(
            session,
            AuditAction.ADMIN_PASSWORD_RESET,
            actor_id=None,
            now=now,
            target_type="user",
            target_id=user.id,
        )
        session.commit()
    return password


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coverage_api.manage",
        description="Management commands for AFF4-L Coverage Lab.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    loop = sub.add_parser("process-loop", help="Process queued runs in a local loop.")
    loop.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Seconds to pause when the queue is empty (default: 2.0).",
    )
    loop.add_argument(
        "--budget",
        type=float,
        default=None,
        help="Time budget in seconds for each batch (default: COVERAGE_PROCESS_BUDGET_SECONDS).",
    )
    loop.add_argument(
        "--once",
        action="store_true",
        help="Process a single batch and exit.",
    )

    demo = sub.add_parser("seed-demo", help="Build and run the public demonstration run set.")
    demo.add_argument(
        "--rebuild",
        action="store_true",
        help="Create a new demonstration run set even if one already exists.",
    )

    sub.add_parser("maintenance", help="Run retention, account deletion and cleanup.")
    sub.add_parser(
        "purge-deleted-accounts",
        help="Apply the erasure ledger and purge accounts marked for deletion.",
    )

    promote = sub.add_parser("set-admin", help="Grant or revoke the admin role by username.")
    promote.add_argument("username", help="Local account username.")
    promote.add_argument("--revoke", action="store_true", help="Revoke admin instead of granting.")

    reset = sub.add_parser("reset-password", help="Generate a new random password for a username.")
    reset.add_argument("username", help="Local account username.")

    clean = sub.add_parser(
        "reset-db",
        help="Empty the database and stored objects to start from a clean state.",
    )
    clean.add_argument(
        "--yes",
        action="store_true",
        help="Required confirmation flag to clear all rows and stored objects.",
    )
    clean.add_argument(
        "--keep-users",
        action="store_true",
        help="Keep accounts, sessions, sign-in states and the erasure ledger.",
    )
    clean.add_argument(
        "--seed-demo",
        action="store_true",
        help="Rebuild the public demonstration run set right after resetting.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(list(argv) if argv is not None else None)
    if args.command == "reset-db" and not args.yes:
        sys.stderr.write("Refusing to clear the database without --yes.\n")
        return 2
    settings = get_api_settings()
    configure_logging(settings.log_level)
    context = ApiContext.from_settings(settings)
    try:
        if args.command == "process-loop":
            if args.once:
                report = process_once(context, budget_seconds=args.budget)
                sys.stdout.write(json.dumps(report.__dict__) + "\n")
            else:
                process_loop(context, interval_seconds=args.interval, budget_seconds=args.budget)
            return 0
        if args.command == "seed-demo":
            run_set_id, created = seed_demo(context, rebuild=args.rebuild)
            sys.stdout.write(json.dumps({"run_set_id": run_set_id, "created": created}) + "\n")
            return 0
        if args.command == "maintenance":
            maint = run_maintenance_command(context)
            sys.stdout.write(json.dumps(maint.__dict__) + "\n")
            return 0
        if args.command == "purge-deleted-accounts":
            removed = purge_deleted_accounts_command(context)
            sys.stdout.write(json.dumps({"deleted_accounts": removed}) + "\n")
            return 0
        if args.command == "set-admin":
            ok = set_admin_command(context, args.username, revoke=args.revoke)
            if not ok:
                sys.stderr.write(f"Account not found: {args.username}\n")
                return 1
            sys.stdout.write(
                json.dumps({"username": args.username, "is_admin": not args.revoke}) + "\n"
            )
            return 0
        if args.command == "reset-password":
            generated = reset_password_command(context, args.username)
            if generated is None:
                sys.stderr.write(f"Account not found: {args.username}\n")
                return 1
            sys.stdout.write(json.dumps({"username": args.username, "password": generated}) + "\n")
            return 0
        if args.command == "reset-db":
            reset_report, demo_run_set_id = reset_db_command(
                context,
                keep_users=args.keep_users,
                seed_demo_after=args.seed_demo,
            )
            sys.stdout.write(
                json.dumps({**reset_report.__dict__, "demo_run_set_id": demo_run_set_id}) + "\n"
            )
            return 0
    finally:
        context.engine.dispose()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

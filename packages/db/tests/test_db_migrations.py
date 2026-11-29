import datetime as dt
import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import main as alembic_main
from alembic.migration import MigrationContext
from alembic.util import CommandError
from sqlalchemy import Connection, Engine, create_engine, inspect, pool, text
from sqlalchemy.exc import ProgrammingError
from sqlmodel import Session, SQLModel

from coverage_db.accounts import ensure_system_user, resolve_session
from coverage_db.engine import connection_options, create_db_engine, sqlalchemy_url
from coverage_db.models import ALL_TABLES, USER_OWNED_TABLES, autogenerate_includes
from coverage_db.testing import (
    TestDatabase,
    alembic_config,
    drop_schema,
    new_test_schema,
    upgrade,
)

pytestmark = pytest.mark.postgres


def test_migrations_create_every_table_and_the_procrastinate_schema(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    assert {str(model.__tablename__) for model in ALL_TABLES} <= tables
    assert {"procrastinate_jobs", "procrastinate_events", "procrastinate_workers"} <= tables
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        functions = connection.execute(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'procrastinate_defer_jobs_v2'")
        ).scalar_one()
    assert version == "0004"
    assert functions >= 1


def test_models_match_the_migrated_schema(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"include_name": autogenerate_includes, "compare_type": True},
        )
        assert compare_metadata(context, SQLModel.metadata) == []


def test_every_user_owned_table_has_an_indexed_owner(engine: Engine) -> None:
    inspector = inspect(engine)
    for model in USER_OWNED_TABLES:
        table = str(model.__tablename__)
        indexed = {tuple(index["column_names"]) for index in inspector.get_indexes(table)}
        assert ("owner_id",) in indexed, table


@pytest.fixture
def scratch(test_database: TestDatabase) -> Iterator[tuple[str, Connection]]:
    """A schema of its own at revision 0003, with an open connection (not in a transaction)."""
    schema = new_test_schema()
    upgrade(test_database.url, schema, "0003")
    engine = create_engine(
        sqlalchemy_url(test_database.url),
        poolclass=pool.NullPool,
        connect_args=connection_options(schema),
    )
    try:
        with engine.connect() as connection:
            yield schema, connection
    finally:
        engine.dispose()
        drop_schema(test_database.url, schema)


def _migrate(connection: Connection, schema: str, revision: str, *, down: bool = False) -> None:
    config = alembic_config()
    config.attributes["connection"] = connection
    config.attributes["schema"] = schema
    if down:
        command.downgrade(config, revision)
    else:
        command.upgrade(config, revision)
    connection.commit()


def test_0003_and_0002_downgrade_and_the_initial_revision_refuses(
    scratch: tuple[str, Connection],
) -> None:
    schema, connection = scratch
    _migrate(connection, schema, "0002", down=True)
    columns = {column["name"] for column in inspect(connection).get_columns("run")}
    assert "share_link_id" not in columns
    _migrate(connection, schema, "0001", down=True)
    assert "rate_limit_window" not in inspect(connection).get_table_names()
    with pytest.raises((NotImplementedError, CommandError)):
        _migrate(connection, schema, "base", down=True)
    connection.rollback()
    _migrate(connection, schema, "0003")
    tables = set(inspect(connection).get_table_names())
    assert {"rate_limit_window", "pending_upload", "oauth_state"} <= tables


def test_the_0004_downgrade_is_refused_and_changes_nothing(
    scratch: tuple[str, Connection],
) -> None:
    schema, connection = scratch
    _migrate(connection, schema, "head")
    with pytest.raises(RuntimeError, match="Downgrade to 0003 refused"):
        _migrate(connection, schema, "0003", down=True)
    connection.rollback()
    version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == "0004"
    columns = {column["name"] for column in inspect(connection).get_columns("user")}
    assert {"username", "password_hash", "is_admin", "is_system"} <= columns


OAUTH_ROWS = [
    # id, provider, subject, display name, email, role, deleted
    (1, "github", "ABC", "Upper Case", "upper@example.test", "admin", False),
    (2, "system", "demo", "AFF4-L Coverage Lab demonstration", None, "user", False),
    (3, "github", "abc", "Lower Case", None, "user", False),
    (4, "github", "abc-3", "Suffix Clash", None, "user", False),
    (5, "google", "1" * 40, "Long Subject", "long@example.test", "user", False),
    (6, "github", "a.b@c", "Odd Subject", None, "user", True),
    (7, "google", "109876543210987654321", "Google Fixture", "g@example.test", "user", False),
]
"""Fixture accounts as revision 0003 stored them (fixtures, not real people)."""


def test_0004_turns_oauth_accounts_into_local_accounts_without_passwords(
    scratch: tuple[str, Connection],
) -> None:
    schema, connection = scratch
    created = dt.datetime(2026, 11, 20, 8, 0, 0, tzinfo=dt.UTC)
    for user_id, provider, subject, name, email, role, deleted in OAUTH_ROWS:
        connection.execute(
            text(
                'INSERT INTO "user" (id, provider, subject, display_name, email, role, '
                "deleted_at, created_at) VALUES (:id, :provider, :subject, :name, :email, "
                ":role, :deleted, :created)"
            ),
            {
                "id": user_id,
                "provider": provider,
                "subject": subject,
                "name": name,
                "email": email,
                "role": role,
                "deleted": created if deleted else None,
                "created": created,
            },
        )
    connection.execute(
        text(
            "INSERT INTO session (token_hash, user_id, csrf_token, created_at, last_seen_at, "
            "expires_at) VALUES (:hash, 1, 'csrf', :now, :now, :later)"
        ),
        {"hash": "a" * 64, "now": created, "later": created + dt.timedelta(days=14)},
    )
    connection.execute(
        text(
            "INSERT INTO oauth_state (state_hash, provider, code_verifier, nonce, next_path, "
            "created_at, expires_at) VALUES (:hash, 'github', 'v', 'n', '/', :now, :now)"
        ),
        {"hash": "b" * 64, "now": created},
    )
    connection.commit()

    _migrate(connection, schema, "head")

    rows = connection.execute(
        text(
            "SELECT id, username, display_name, password_hash, is_admin, is_system, "
            'deleted_at IS NOT NULL FROM "user" ORDER BY id'
        )
    ).all()
    assert [(row[0], row[1]) for row in rows] == [
        (1, "github-abc"),
        (2, "demo"),
        (3, "github-abc-3"),  # the same name as id 1 once lowered: id 3 gets its id appended
        (4, "github-abc-3-4"),  # its own name was given to id 3 first
        (5, "google-" + "1" * 25),  # cut to 32 characters
        (6, "github-a-b-c"),
        (7, "google-109876543210987654321"),
    ]
    assert [row[2] for row in rows] == [row[3] for row in OAUTH_ROWS]  # display names kept
    assert all(row[3] is None for row in rows)  # nobody can sign in until a reset
    assert not any(row[4] for row in rows)  # the old admin role is not carried over
    assert [row[0] for row in rows if row[5]] == [2]
    assert [row[0] for row in rows if row[6]] == [6]  # still awaiting deletion
    columns = {column["name"] for column in inspect(connection).get_columns("user")}
    assert not {"provider", "subject", "email", "role"} & columns
    assert "oauth_state" not in inspect(connection).get_table_names()
    assert connection.execute(text("SELECT count(*) FROM session")).scalar_one() == 0
    checks = (
        connection.execute(
            text(
                "SELECT conname FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE t.relname = 'user' AND n.nspname = :schema ORDER BY conname"
            ),
            {"schema": schema},
        )
        .scalars()
        .all()
    )
    assert checks == [
        "ck_user_system_without_password",
        "ck_user_username_format",
        "pk_user",
        "uq_user_username",
    ]
    connection.commit()
    with Session(connection) as session:
        system = ensure_system_user(session, created)  # the demo account is still the system's
        assert system.id == 2
        assert resolve_session(session, "any token", created) is None
        session.rollback()


def test_everything_lives_in_the_lab_schema_and_nothing_in_public(
    engine: Engine, test_database: TestDatabase
) -> None:
    with engine.connect() as connection:
        tables = connection.execute(
            text(
                "SELECT DISTINCT n.nspname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind = 'r' AND (c.relname LIKE 'procrastinate%' "
                "OR c.relname IN ('alembic_version', 'user', 'run', 'container')) "
                "AND n.nspname IN (:schema, 'public')"
            ),
            {"schema": test_database.schema},
        ).all()
        functions = connection.execute(
            text(
                "SELECT DISTINCT n.nspname FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE p.proname LIKE 'procrastinate%' AND n.nspname IN (:schema, 'public')"
            ),
            {"schema": test_database.schema},
        ).all()
        search_path = connection.execute(text("SHOW search_path")).scalar_one()
    assert {row[0] for row in tables} == {test_database.schema}
    assert {row[0] for row in functions} == {test_database.schema}
    assert search_path == test_database.schema


def test_alembic_command_line_upgrades_from_the_repository_root(
    test_database: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`alembic upgrade head` as CI, the migrate unit and developers run it."""
    root = Path(__file__).resolve().parents[3]
    assert (root / "pyproject.toml").is_file()
    schema = new_test_schema()
    monkeypatch.chdir(root)
    monkeypatch.setenv("COVERAGE_DATABASE_URL", test_database.url)
    # A developer's .env in the repository root may name a real migration database;
    # the environment wins over it.
    monkeypatch.setenv("COVERAGE_ADMIN_DATABASE_URL", test_database.url)
    monkeypatch.setenv("COVERAGE_DATABASE_SCHEMA", schema)
    try:
        alembic_main(["upgrade", "head"])
        alembic_main(["upgrade", "head"])  # a second run finds nothing to do
        engine = create_db_engine(test_database.url, schema)
        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        engine.dispose()
        assert version == "0004"
    finally:
        drop_schema(test_database.url, schema)


def test_migrations_run_as_a_role_that_owns_the_schema_but_may_not_create_schemas(
    test_database: TestDatabase,
) -> None:
    """The Supabase lab role owns the pre-created `coverage` schema and has no CREATE
    on the database; PostgreSQL checks that privilege even for CREATE SCHEMA IF NOT
    EXISTS, so the migrations must look the schema up first."""
    admin_url = sqlalchemy_url(test_database.url)
    admin = create_engine(admin_url, poolclass=pool.NullPool, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        may = connection.execute(
            text(
                "SELECT rolsuper OR (rolcreaterole AND rolcreatedb) FROM pg_roles "
                "WHERE rolname = current_user"
            )
        ).scalar_one()
    if not may:
        admin.dispose()
        pytest.skip("the test role cannot create roles and databases for this check")
    suffix = secrets.token_hex(4)
    role, database, password = (
        f"coverage_app_{suffix}",
        f"coverage_priv_{suffix}",
        secrets.token_hex(16),
    )
    with admin.connect() as connection:
        connection.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}'"))
        connection.execute(text(f'CREATE DATABASE "{database}"'))
        connection.execute(text(f'REVOKE CREATE ON DATABASE "{database}" FROM PUBLIC'))
    owner = create_engine(
        admin_url.set(database=database), poolclass=pool.NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        with owner.connect() as connection:
            connection.execute(text(f'CREATE SCHEMA coverage AUTHORIZATION "{role}"'))
        owner.dispose()
        app_url = admin_url.set(username=role, password=password, database=database)
        app = create_engine(app_url, poolclass=pool.NullPool)
        with app.connect() as connection, pytest.raises(ProgrammingError):
            connection.execute(text("CREATE SCHEMA IF NOT EXISTS coverage"))
        app.dispose()
        upgrade(app_url.render_as_string(hide_password=False), "coverage")
        migrated = create_db_engine(app_url.render_as_string(hide_password=False), "coverage")
        with migrated.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        migrated.dispose()
        assert version == "0004"
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
            connection.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        admin.dispose()


def test_downgrading_past_0002_is_refused_while_runs_wait_for_an_import(
    scratch: tuple[str, Connection],
) -> None:
    """Revision 0002 refuses while a run waits for an imported manifest (rows as 0003
    stores them; 0004 itself can no longer be downgraded)."""
    schema, connection = scratch
    now = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)
    statements = (
        'INSERT INTO "user" (id, provider, subject, display_name, role, created_at) '
        "VALUES (1, 'github', '98', 'Fixture user', 'user', :now)",
        "INSERT INTO container (id, owner_id, digest, storage_path, size, origin, "
        "display_name, created_at) VALUES "
        "(1, 1, :digest, '1/source.aff4l', 10, 'built', 'source', :now), "
        "(2, 1, :digest, '1/mutated.aff4l', 10, 'mutated', 'mutated', :now)",
        "INSERT INTO mutation (id, owner_id, source_container_id, mutated_container_id, "
        "catalog_id, hash_algorithm, signature_form, recipe, recipe_digest, changed_members, "
        "created_at) VALUES (1, 1, 1, 2, 'M12', 'sha256', 'cms', '{}', :digest, '[]', :now)",
        "INSERT INTO verifier (id, key, display_name, version, mode, capability_table, "
        "confirmed, created_at, updated_at) VALUES "
        "(1, 'aff4-forensic', 'aff4-forensic', '0.1.2', 'automated', '{}', false, :now, :now)",
        "INSERT INTO run (owner_id, mutation_id, verifier_id, catalog_id, hash_algorithm, "
        "signature_form, status, manual, imported, attempts, created_at) VALUES "
        "(1, 1, 1, 'M12', 'sha256', 'cms', 'awaiting_import', false, false, 0, :now)",
    )
    for statement in statements:
        connection.execute(text(statement), {"now": now, "digest": "0" * 64})
    connection.commit()
    with pytest.raises(RuntimeError, match="awaiting_import"):
        _migrate(connection, schema, "0001", down=True)
    connection.rollback()
    version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    waiting = connection.execute(
        text("SELECT count(*) FROM run WHERE status = 'awaiting_import'")
    ).scalar_one()
    assert version == "0002"  # each revision is its own transaction: 0003 went, 0002 refused
    assert waiting == 1
    _migrate(connection, schema, "head")

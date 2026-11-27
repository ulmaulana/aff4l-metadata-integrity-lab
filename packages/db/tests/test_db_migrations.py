from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import main as alembic_main
from alembic.migration import MigrationContext
from alembic.util import CommandError
from sqlalchemy import Engine, inspect, text
from sqlmodel import SQLModel

from coverage_db.engine import create_db_engine
from coverage_db.models import ALL_TABLES, USER_OWNED_TABLES, autogenerate_includes
from coverage_db.testing import TestDatabase, alembic_config, drop_schema, new_test_schema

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
    assert version == "0002"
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


def test_0002_downgrades_and_the_initial_revision_refuses(
    engine: Engine, test_database: TestDatabase
) -> None:
    with engine.connect() as connection:
        config = alembic_config()
        config.attributes["connection"] = connection
        config.attributes["schema"] = test_database.schema
        command.downgrade(config, "0001")
        assert "rate_limit_window" not in inspect(connection).get_table_names()
        with pytest.raises((NotImplementedError, CommandError)):
            command.downgrade(config, "base")
        command.upgrade(config, "head")
        connection.commit()
    tables = set(inspect(engine).get_table_names())
    assert {"rate_limit_window", "pending_upload"} <= tables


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
    monkeypatch.setenv("COVERAGE_DATABASE_SCHEMA", schema)
    try:
        alembic_main(["upgrade", "head"])
        alembic_main(["upgrade", "head"])  # a second run finds nothing to do
        engine = create_db_engine(test_database.url, schema)
        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        engine.dispose()
        assert version == "0002"
    finally:
        drop_schema(test_database.url, schema)

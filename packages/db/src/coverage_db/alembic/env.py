"""Alembic environment for AFF4-L Coverage Lab.

`alembic upgrade head` from the repository root finds this environment through
`[tool.alembic] script_location = "coverage_db:alembic"` in the root
pyproject.toml. The database URL comes from COVERAGE_ADMIN_DATABASE_URL (the
Supabase session pooler in production) or, when that is unset, from
COVERAGE_DATABASE_URL; both take the SQLAlchemy `postgresql+psycopg://` form
or plain `postgresql://`. The schema is COVERAGE_DATABASE_SCHEMA (default
`coverage`).

The schema is created if needed. Connections carry it in their startup
options (`-c search_path=<schema>`) and prepare no statements, exactly like
the api's, so nothing depends on session state even through a transaction
pooler. The lab's tables, the Procrastinate schema and Alembic's version table
all live in that schema and never in `public`.

Tests and tools may instead hand over an open connection (not inside a
transaction, created with `connection_options(schema)`) in
`config.attributes["connection"]` and its schema in `config.attributes["schema"]`,
or set `sqlalchemy.url` on the configuration.
"""

from alembic import context
from sqlalchemy import Connection, create_engine, pool, text
from sqlmodel import SQLModel

from coverage_db.engine import connection_options, sqlalchemy_url
from coverage_db.models import autogenerate_includes  # importing registers every table
from coverage_db.settings import DatabaseSettings, check_schema_name

config = context.config
target_metadata = SQLModel.metadata


def _settings() -> DatabaseSettings:
    return DatabaseSettings()  # type: ignore[call-arg]  # read from the environment


def _database_url() -> str:
    configured = config.get_alembic_option("sqlalchemy.url")
    if isinstance(configured, str) and configured:
        return configured
    return _settings().migration_url


def _schema() -> str:
    supplied = config.attributes.get("schema")
    if isinstance(supplied, str):
        return check_schema_name(supplied)
    return _settings().database_schema


def _prepare_schema(connection: Connection, schema: str) -> None:
    """Create the schema only when it is missing.

    PostgreSQL checks the database-level CREATE privilege before it checks
    existence, so even `CREATE SCHEMA IF NOT EXISTS` fails for a role that owns
    a pre-created schema but may not create schemas (the Supabase lab role).
    """
    exists = connection.execute(
        text("SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = :schema"), {"schema": schema}
    ).first()
    if exists is None:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.commit()


def _configure(connection: Connection, schema: str) -> None:
    _prepare_schema(connection, schema)
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_name=autogenerate_includes,
        version_table_schema=schema,
        compare_type=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_offline() -> None:
    schema = _schema()
    context.configure(
        url=sqlalchemy_url(_database_url()).render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        version_table_schema=schema,
        transaction_per_migration=True,
    )
    # The schema name passed check_schema_name: a lowercase identifier, safe to quote.
    context.execute(
        "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace "  # noqa: S608
        f"WHERE nspname = '{schema}') THEN CREATE SCHEMA \"{schema}\"; END IF; END $$"
    )
    context.execute(f"SELECT pg_catalog.set_config('search_path', '{schema}', false)")
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    schema = _schema()
    supplied = config.attributes.get("connection")
    if isinstance(supplied, Connection):
        _configure(supplied, schema)
        return
    engine = create_engine(
        sqlalchemy_url(_database_url()),
        poolclass=pool.NullPool,
        connect_args=connection_options(schema),
    )
    with engine.connect() as connection:
        _configure(connection, schema)
    engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()

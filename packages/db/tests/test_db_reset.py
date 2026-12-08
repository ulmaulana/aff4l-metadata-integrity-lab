"""`reset_database` (manage reset-db): empties the lab's schema, never the migration state."""

import datetime as dt
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, create_engine, event, inspect, pool, text
from sqlmodel import Session

from coverage_core.adapters import ReferenceAdapter
from coverage_core.mutations import MutationId
from coverage_core.profile import Profile
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_db import accounts, operations, reset
from coverage_db.engine import connection_options
from coverage_db.models import ALL_TABLES, User
from coverage_db.queue import RunDeferrer
from coverage_db.quotas import QuotaLimits
from coverage_db.reset import (
    LOCAL_HOSTS,
    ResetRefused,
    ResetReport,
    check_local_connection,
    check_local_target,
    is_loopback,
    lab_tables,
    reset_database,
)
from coverage_db.settings import sqlalchemy_url
from coverage_db.storage import (
    FileKind,
    LocalObjectStore,
    ObjectStore,
    ledger_key,
    new_key,
    unit_of_work,
)
from coverage_db.testing import TestDatabase

NOW = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=dt.UTC)
CMS_SHA256 = Profile(HashAlgorithm.SHA256, SignatureForm.CMS)


def local_reset(engine: Engine, store: ObjectStore, *, keep_users: bool = False) -> ResetReport:
    """Reset the test schema; a CI database on another host is allowed explicitly."""
    return reset_database(
        engine, store, keep_users=keep_users, allow_remote=engine.url.host not in LOCAL_HOSTS
    )


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one())  # noqa: S608


def populate(
    db: Session,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> User:
    """An account with a session, a container, a run set with queued runs and a ledger entry."""
    user = make_user("reset")
    accounts.create_session(db, user.id, NOW)
    db.commit()
    with unit_of_work(db, store) as files:
        source = operations.store_upload(
            db,
            files,
            owner_id=user.id,
            data=cms_bytes,
            display_name="src",
            now=NOW,
            quota=QuotaLimits(),
        )
        operations.create_run_set(
            db,
            files,
            deferrer,
            owner_id=user.id,
            request=operations.RunSetRequest(
                name="Fixture run set",
                sources={SignatureForm.CMS: source},
                profiles=[CMS_SHA256],
                mutations=[MutationId.M1],
                adapters=[ReferenceAdapter()],
            ),
            now=NOW,
            quota=QuotaLimits(),
        )
    store.put(ledger_key("a" * 64), b"{}", "application/json")
    return user


@pytest.mark.postgres
def test_reset_empties_every_table_and_the_stored_files_but_keeps_the_migration_state(
    db: Session,
    engine: Engine,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    populate(db, store, deferrer, make_user, cms_bytes)
    db.close()
    assert count(engine, "user") == 1
    assert count(engine, "run") > 0
    assert count(engine, "procrastinate_jobs") > 0
    assert list(store.list_objects())

    report = local_reset(engine, store)

    tables = set(inspect(engine).get_table_names())
    assert {str(model.__tablename__) for model in ALL_TABLES} <= tables
    cleared = tables - {"alembic_version"}
    assert report.tables_cleared == len(cleared)
    assert report.tables_kept == 1
    assert report.kept_users is False
    for table in sorted(cleared):
        assert count(engine, table) == 0, table
    assert count(engine, "alembic_version") == 1
    assert report.objects_removed >= 1
    assert report.ledger_entries_removed == 1
    assert list(store.list_objects()) == []
    assert list(store.list_ledger()) == []
    assert list(store.root.iterdir()) == []


@pytest.mark.postgres
def test_reset_restarts_identities_so_the_next_account_is_number_one(
    db: Session, engine: Engine, store: LocalObjectStore, make_user: Callable[[str], User]
) -> None:
    make_user("first")
    db.close()
    local_reset(engine, store)
    with Session(engine, expire_on_commit=False) as fresh:
        created = accounts.create_user(
            fresh,
            username="fixture-again",
            display_name="Fixture again",
            password_hash=None,
            now=NOW,
        )
        assert created is not None
        fresh.commit()
        assert created.id == 1


@pytest.mark.postgres
def test_reset_keeping_users_keeps_accounts_and_ledger_but_ends_sessions(
    db: Session,
    engine: Engine,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    make_user: Callable[[str], User],
    cms_bytes: bytes,
) -> None:
    user = populate(db, store, deferrer, make_user, cms_bytes)
    db.close()
    username = user.username
    assert count(engine, "session") == 1

    report = local_reset(engine, store, keep_users=True)

    assert report.kept_users is True
    assert report.tables_kept == 2  # user and alembic_version
    assert report.ledger_entries_removed == 0
    assert count(engine, "user") == 1
    with Session(engine) as check:
        kept = accounts.get_user_by_username(check, username)
        assert kept is not None
        assert kept.id == user.id
    for table in ("session", "container", "run", "run_set", "mutation", "procrastinate_jobs"):
        assert count(engine, table) == 0, table
    assert count(engine, "alembic_version") == 1
    assert list(store.list_objects()) == []
    assert len(list(store.list_ledger())) == 1


@pytest.mark.postgres
def test_reset_leaves_the_schema_at_the_migration_head(
    engine: Engine, store: LocalObjectStore
) -> None:
    local_reset(engine, store)
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        functions = connection.execute(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'procrastinate_defer_jobs_v2'")
        ).scalar_one()
    assert version == "0004"
    assert functions >= 1


@pytest.mark.postgres
def test_reset_picks_up_a_table_that_no_model_lists(
    engine: Engine, store: LocalObjectStore
) -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE reset_probe (id serial PRIMARY KEY)"))
        connection.execute(text("INSERT INTO reset_probe DEFAULT VALUES"))
    try:
        cleared, kept = lab_tables(engine, keep_users=True)
        assert "reset_probe" in cleared
        assert set(kept) == {"alembic_version", "user"}
        local_reset(engine, store, keep_users=True)
        assert count(engine, "reset_probe") == 0
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS reset_probe"))


def remote_engine() -> Engine:
    """An engine for a host that is not local; it never connects."""
    return create_engine("postgresql+psycopg://lab:not-a-secret@db.example.test:5432/lab")


def test_reset_refuses_a_database_that_is_not_local(store: LocalObjectStore) -> None:
    store.put(new_key(1, FileKind.CONTAINER), b"data", "application/octet-stream")
    with pytest.raises(ResetRefused) as refused:
        reset_database(remote_engine(), store)
    assert "not on this machine" in str(refused.value)
    assert "example.test" not in str(refused.value)
    assert "not-a-secret" not in str(refused.value)
    assert len(list(store.list_objects())) == 1  # nothing was removed


def test_reset_refuses_storage_that_is_not_the_local_directory() -> None:
    class RemoteStore:
        """Anything that is not a LocalObjectStore: no method may be reached."""

    engine = create_engine("postgresql+psycopg://lab@127.0.0.1:5432/lab")
    with pytest.raises(ResetRefused, match="not the local directory"):
        reset_database(engine, RemoteStore())  # type: ignore[arg-type]


def test_reset_refuses_a_host_less_url(store: LocalObjectStore) -> None:
    engine = create_engine("postgresql+psycopg:///lab")
    with pytest.raises(ResetRefused):
        reset_database(engine, store)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "LOCALHOST", "[::1]"])
def test_local_hosts_pass_the_guard(host: str, tmp_path: Path) -> None:
    engine = create_engine(f"postgresql+psycopg://lab@{host}:5432/lab")
    check_local_target(engine, LocalObjectStore(tmp_path))


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://lab@localhost.evil.example:5432/lab",
        "postgresql+psycopg://lab@127.0.0.1.nip.io:5432/lab",
        "postgresql+psycopg://lab@localhost,db.example.test:5432/lab",
        "postgresql+psycopg://lab@localhost:5432/lab?host=db.example.test",
        "postgresql+psycopg://lab@localhost:5432/lab?HOST=db.example.test",
        "postgresql+psycopg://lab@localhost:5432/lab?host=/var/run/postgresql",
        "postgresql+psycopg://lab@/lab?host=localhost&host=db.example.test",
        "postgresql+psycopg://lab@127.0.0.1:5432/lab?hostaddr=203.0.113.5",
        "postgresql+psycopg://lab@localhost:5432/lab?service=production",
        "postgresql+psycopg://lab@localhost:5432/lab?servicefile=prod.conf",
        "postgresql+psycopg://lab@127.0.0.2:5432/lab",
        "postgresql+psycopg://lab@0.0.0.0:5432/lab",
    ],
)
def test_urls_that_hide_or_redirect_the_host_are_refused_before_connecting(
    url: str, store: LocalObjectStore
) -> None:
    store.put(new_key(1, FileKind.CONTAINER), b"data", "application/octet-stream")
    with pytest.raises(ResetRefused) as refused:
        reset_database(create_engine(url), store)
    assert refused.value.code == "not_local"
    assert "example" not in str(refused.value)
    assert len(list(store.list_objects())) == 1


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("127.0.0.1", True),
        ("127.0.0.53", True),
        ("::1", True),
        ("203.0.113.5", False),
        ("2001:db8::1", False),
        ("", False),
        ("localhost", False),
        ("/var/run/postgresql", False),
    ],
)
def test_only_loopback_addresses_count_as_local(address: str, expected: bool) -> None:
    assert is_loopback(address) is expected


def require_local(engine: Engine) -> None:
    """The connection checks only apply to a test database on this machine."""
    if engine.url.host not in LOCAL_HOSTS:
        pytest.skip("the test database is not on this machine")


@pytest.mark.postgres
def test_the_local_test_database_passes_the_connection_check(engine: Engine) -> None:
    require_local(engine)
    with engine.connect() as connection:
        check_local_connection(connection)


@pytest.mark.postgres
def test_a_connection_that_reached_another_address_is_refused_and_nothing_changes(
    db: Session,
    engine: Engine,
    store: LocalObjectStore,
    make_user: Callable[[str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As with PGHOSTADDR or a service file: the URL says localhost, libpq went elsewhere."""
    require_local(engine)
    make_user("kept")
    db.close()
    store.put(new_key(1, FileKind.CONTAINER), b"data", "application/octet-stream")

    def elsewhere(connection: Connection) -> str:
        return "203.0.113.5"

    monkeypatch.setattr(reset, "server_address", elsewhere)
    with pytest.raises(ResetRefused) as refused:
        reset_database(engine, store)
    assert refused.value.code == "not_local"
    assert count(engine, "user") == 1
    assert len(list(store.list_objects())) == 1


@pytest.mark.postgres
def test_a_supabase_server_is_refused_even_on_a_loopback_address(
    db: Session,
    engine: Engine,
    store: LocalObjectStore,
    make_user: Callable[[str], User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tunnel to Supabase looks local; its supabase_admin role gives it away."""
    require_local(engine)
    make_user("kept")
    db.close()
    monkeypatch.setattr(reset, "SUPABASE_PROBE", text("SELECT true"))
    with pytest.raises(ResetRefused, match="Supabase") as refused:
        reset_database(engine, store)
    assert refused.value.code == "not_local"
    assert count(engine, "user") == 1


def engine_with_search_path(test_database: TestDatabase, schema: str | None) -> Engine:
    """An engine on the test database with another (or the server's default) search path."""
    connect_args = connection_options(schema) if schema else {}
    return create_engine(
        sqlalchemy_url(test_database.url), poolclass=pool.NullPool, connect_args=connect_args
    )


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("schema", "message"),
    [(None, "not on the lab's schema"), ("reset_missing_schema", "run the migrations first")],
)
def test_a_connection_outside_the_lab_schema_is_refused(
    test_database: TestDatabase,
    store: LocalObjectStore,
    schema: str | None,
    message: str,
) -> None:
    """Without the lab's search path the server default (public) would be emptied."""
    other = engine_with_search_path(test_database, schema)
    try:
        with pytest.raises(ResetRefused, match=message) as refused:
            reset_database(other, store, allow_remote=other.url.host not in LOCAL_HOSTS)
        assert refused.value.code == "no_lab_schema"
    finally:
        other.dispose()


@pytest.mark.postgres
def test_the_truncate_names_the_lab_schema_explicitly(
    engine: Engine, store: LocalObjectStore
) -> None:
    statements: list[str] = []

    def record(*arguments: object) -> None:
        statements.append(str(arguments[2]))  # (connection, cursor, statement, ...)

    event.listen(engine, "before_cursor_execute", record)
    try:
        local_reset(engine, store)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    (truncate,) = [statement for statement in statements if statement.startswith("TRUNCATE")]
    with engine.connect() as connection:
        schema = connection.execute(text("SELECT current_schema()")).scalar_one()
    assert f'{schema}."user"' in truncate
    assert "CASCADE" not in truncate

"""Fixtures for apps/api.

Database-backed tests need COVERAGE_TEST_DATABASE_URL (marker `postgres`); each
test session migrates its own schema. Storage is the local backend in a
temporary directory. Helpers live in coverage_api.testing.

The fixture accounts register through the API like any visitor. The admin
fixture then gets the role the way the operator gives it, with
`manage set-admin`. Every test client shares one client address, so the
registration limit is raised here; the throttle tests set the real limits.
"""

import dataclasses
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from coverage_api import manage
from coverage_api.app import create_app
from coverage_api.context import ApiContext
from coverage_api.testing import (
    ADMIN_USERNAME,
    ORIGIN,
    Browser,
    Clock,
    drain_queue,
    fixture_container,
    make_settings,
)
from coverage_api.throttle import DEFAULT_AUTH_LIMITS
from coverage_core.adapters import registry
from coverage_core.spec import SignatureForm
from coverage_db.engine import create_db_engine
from coverage_db.queue import ProcrastinateDeferrer, RunDeferrer
from coverage_db.queue import create_app as create_queue
from coverage_db.storage import LocalObjectStore
from coverage_db.testing import (
    TestDatabase,
    database_url_for_tests,
    migrated_schema,
    truncate_all,
)


@pytest.fixture(scope="session")
def test_database() -> Iterator[TestDatabase]:
    base = database_url_for_tests()
    if base is None:
        pytest.skip("COVERAGE_TEST_DATABASE_URL is not set; PostgreSQL tests are skipped")
    with migrated_schema(base) as database:
        yield database


@pytest.fixture(scope="session")
def engine(test_database: TestDatabase) -> Iterator[Engine]:
    created = create_db_engine(test_database.url, test_database.schema)
    yield created
    created.dispose()


@pytest.fixture(scope="session")
def deferrer(test_database: TestDatabase) -> RunDeferrer:
    return ProcrastinateDeferrer(create_queue(test_database.url, test_database.schema))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path) -> LocalObjectStore:
    created = LocalObjectStore(tmp_path / "store")
    created.ensure_root()
    return created


@pytest.fixture
def context(
    engine: Engine,
    test_database: TestDatabase,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    clock: Clock,
) -> ApiContext:
    truncate_all(engine)
    url, schema = test_database.url, test_database.schema
    return ApiContext(
        settings=make_settings(url, schema, store.root),
        engine=engine,
        store=store,
        deferrer=deferrer,
        queue_app_factory=lambda: create_queue(url, schema),
        adapters=registry,
        clock=clock,
        rate_limit_per_minute=100_000,
        auth_limits=dataclasses.replace(DEFAULT_AUTH_LIMITS, registrations_per_hour=10_000),
        rate_limit_key=b"fixture rate limit key",
    )


@pytest.fixture
def app(context: ApiContext) -> FastAPI:
    return create_app(context)


@pytest.fixture
def browser_factory(app: FastAPI) -> Iterator[Callable[[], Browser]]:
    clients: list[TestClient] = []

    def make() -> Browser:
        client = TestClient(app, base_url=ORIGIN)
        client.__enter__()
        clients.append(client)
        return Browser(client)

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def anonymous(browser_factory: Callable[[], Browser]) -> Browser:
    return browser_factory()


@pytest.fixture
def alice(browser_factory: Callable[[], Browser]) -> Browser:
    browser = browser_factory()
    response = browser.register("alice", display_name="Alice Fixture")
    assert response.status_code == 201, response.text
    return browser


@pytest.fixture
def bob(browser_factory: Callable[[], Browser]) -> Browser:
    browser = browser_factory()
    response = browser.register("bob", display_name="Bob Fixture")
    assert response.status_code == 201, response.text
    return browser


def grant_admin(context: ApiContext, username: str) -> None:
    """What the operator runs: `python -m coverage_api.manage set-admin <username>`."""
    arguments = manage._parser().parse_args(["set-admin", username])
    assert manage.run(arguments, context) == 0


@pytest.fixture
def admin_browser(
    browser_factory: Callable[[], Browser],
    context: ApiContext,
    capsys: pytest.CaptureFixture[str],
) -> Browser:
    browser = browser_factory()
    response = browser.register(ADMIN_USERNAME, display_name="Admin Fixture")
    assert response.status_code == 201, response.text
    grant_admin(context, ADMIN_USERNAME)
    capsys.readouterr()  # the command's JSON line is not part of the test's output
    return browser


@pytest.fixture
def db(engine: Engine, context: ApiContext) -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture(scope="session")
def cms_bytes() -> bytes:
    return fixture_container(SignatureForm.CMS, seed="api-fixture-cms")


@pytest.fixture(scope="session")
def raw_bytes() -> bytes:
    return fixture_container(SignatureForm.RAW, seed="api-fixture-raw")


@pytest.fixture
def worker(context: ApiContext) -> Callable[[], int]:
    """Processes the queue the way pg_cron does; returns how many runs executed."""
    return lambda: drain_queue(context)

"""Fixtures for apps/api.

Database-backed tests need COVERAGE_TEST_DATABASE_URL (marker `postgres`); each
test session migrates its own schema. Helpers live in coverage_api.testing.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from coverage_api.app import create_app
from coverage_api.context import ApiContext
from coverage_api.testing import (
    ADMIN_SUBJECT,
    PUBLIC_URL,
    Browser,
    Clock,
    FakeProviders,
    drain_queue,
    fixture_adapters,
    fixture_container,
    make_settings,
)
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
def providers() -> FakeProviders:
    return FakeProviders()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path) -> LocalObjectStore:
    return LocalObjectStore(tmp_path / "store")


@pytest.fixture
def context(
    engine: Engine,
    test_database: TestDatabase,
    store: LocalObjectStore,
    deferrer: RunDeferrer,
    providers: FakeProviders,
    clock: Clock,
) -> ApiContext:
    truncate_all(engine)
    return ApiContext(
        settings=make_settings(test_database.url, test_database.schema, store.root, providers),
        engine=engine,
        store=store,
        deferrer=deferrer,
        queue_app_factory=lambda: create_queue(test_database.url, test_database.schema),
        adapters=fixture_adapters,
        oauth_transport=httpx.MockTransport(providers.handle),
        clock=clock,
        rate_limit_per_minute=100_000,
    )


@pytest.fixture
def app(context: ApiContext) -> FastAPI:
    return create_app(context)


@pytest.fixture
def browser_factory(app: FastAPI) -> Iterator[Callable[[], Browser]]:
    clients: list[TestClient] = []

    def make() -> Browser:
        client = TestClient(app, base_url=PUBLIC_URL)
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
def alice(browser_factory: Callable[[], Browser], providers: FakeProviders) -> Browser:
    browser = browser_factory()
    assert browser.sign_in(providers, "1001", name="Alice Fixture").status_code == 302
    return browser


@pytest.fixture
def bob(browser_factory: Callable[[], Browser], providers: FakeProviders) -> Browser:
    browser = browser_factory()
    assert browser.sign_in(providers, "1002", name="Bob Fixture").status_code == 302
    return browser


@pytest.fixture
def admin_browser(browser_factory: Callable[[], Browser], providers: FakeProviders) -> Browser:
    browser = browser_factory()
    assert browser.sign_in(providers, ADMIN_SUBJECT, name="Admin Fixture").status_code == 302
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
def worker(engine: Engine, store: LocalObjectStore, deferrer: RunDeferrer) -> Callable[[], int]:
    """Executes every queued run the way the batch processor does; returns how many ran."""
    return lambda: drain_queue(engine, store, deferrer)

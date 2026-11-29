"""Health, rate limit, logs, error shape and the OpenAPI schema."""

import datetime as dt
import json
import logging
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import NullPool, create_engine
from sqlmodel import Session, select

from coverage_api import openapi
from coverage_api.app import create_app
from coverage_api.context import ApiContext
from coverage_api.logs import JsonFormatter
from coverage_api.middleware import DatabaseRateLimiter, client_address
from coverage_api.testing import ORIGIN, Browser, Clock
from coverage_db.models import RateLimitWindow


def scope(headers: dict[str, str], peer: str | None = "203.0.113.9") -> dict[str, object]:
    return {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 50000) if peer else None,
    }


def test_client_address_trusts_only_the_configured_platform_header() -> None:
    spoofed = {"X-Forwarded-For": "198.51.100.1", "X-Real-IP": "198.51.100.2"}
    assert client_address(scope(spoofed), None) == "203.0.113.9"  # local: the socket peer
    assert client_address(scope(spoofed), "x-real-ip") == "198.51.100.2"  # Vercel
    assert client_address(scope({"X-Real-IP": "198.51.100.3, 10.0.0.1"}), "x-real-ip") == (
        "198.51.100.3"
    )
    assert client_address(scope({}), "x-real-ip") == "203.0.113.9"
    assert client_address(scope({}, peer=None), None) == "unknown"


@pytest.mark.postgres
def test_database_rate_limiter_counts_per_address_and_minute(
    context: ApiContext, clock: Clock
) -> None:
    limiter = DatabaseRateLimiter(context.engine, b"fixture key", 3, clock)
    clock.offset = dt.timedelta(0)
    base = clock()
    clock.offset = base.replace(second=10, microsecond=0) - base
    assert [limiter.hit("10.0.0.1") for _ in range(3)] == [None, None, None]
    retry = limiter.hit("10.0.0.1")
    assert retry is not None
    assert 1 <= retry <= 51
    assert limiter.hit("10.0.0.2") is None  # another address has its own window
    clock.offset += dt.timedelta(seconds=60)
    assert limiter.hit("10.0.0.1") is None
    with Session(context.engine) as session:
        stored = session.exec(select(RateLimitWindow.key_hash)).all()
    assert "10.0.0.1" not in str(stored)  # only keyed hashes are stored


@pytest.mark.postgres
def test_ipv6_clients_share_one_window_per_64_prefix(context: ApiContext, clock: Clock) -> None:
    limiter = DatabaseRateLimiter(context.engine, b"fixture key", 2, clock)
    now = clock()
    clock.offset = now.replace(second=5, microsecond=0) - now
    assert limiter.hit("2001:db8:5:6::1") is None
    assert limiter.hit("2001:db8:5:6:ffff::2") is None  # another address, the same /64
    assert limiter.hit("2001:db8:5:6:1234::3") is not None
    assert limiter.hit("2001:db8:5:7::1") is None  # another /64


def test_database_rate_limiter_lets_requests_through_when_the_database_is_down() -> None:
    engine = create_engine(  # nothing listens on port 1; give up after one second
        "postgresql+psycopg://nobody@127.0.0.1:1/none",
        poolclass=NullPool,
        connect_args={"connect_timeout": 1},
    )
    limiter = DatabaseRateLimiter(engine, b"fixture key", 1, lambda: dt.datetime.now(dt.UTC))
    assert limiter.hit("10.0.0.1") is None
    engine.dispose()


def test_json_log_lines_carry_extra_fields_only() -> None:
    record = logging.makeLogRecord(
        {"name": "coverage_api.requests", "levelname": "INFO", "msg": "request", "status": 200}
    )
    line = json.loads(JsonFormatter().format(record))
    assert line["event"] == "request"
    assert line["status"] == 200
    assert set(line) == {"time", "level", "logger", "event", "status"}


JSON_DOWNLOADS = {"exportRunSetJson", "exportSharedRunSetJson", "exportDemoRunSetJson"}
"""File downloads (Content-Disposition: attachment) of the export document."""


def test_openapi_has_stable_unique_operation_ids_and_typed_responses() -> None:
    schema = openapi.build_schema()
    operations = [
        (method, path, operation)
        for path, item in schema["paths"].items()
        for method, operation in item.items()
    ]
    ids = [operation["operationId"] for _, _, operation in operations]
    assert len(ids) == len(set(ids)) == 76
    assert all(re.fullmatch(r"[a-z][A-Za-z]+", value) for value in ids)
    assert all(path.startswith("/api/") for _, path, _ in operations)
    for method, path, operation in operations:
        success = next(
            code for code in operation["responses"] if code.startswith("2") or code == "302"
        )
        content = operation["responses"][success].get("content", {})
        if "application/json" in content and operation["operationId"] not in JSON_DOWNLOADS:
            assert (
                "$ref" in json.dumps(content["application/json"]["schema"])
                or content["application/json"]["schema"]
            ), f"{method} {path} has an untyped JSON response"
        errors = [code for code in operation["responses"] if code.startswith("4")]
        assert errors or path == "/api/health", f"{method} {path} documents no error response"
        if path.startswith("/api/internal/"):
            assert "403" in operation["responses"]
            assert "401" not in operation["responses"]  # never a user session
    assert "ErrorResponse" in schema["components"]["schemas"]


def test_openapi_command_writes_the_schema(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"
    assert openapi.main([str(target)]) == 0
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["info"]["title"] == "AFF4-L Coverage Lab API"
    assert openapi.main([]) == 2


@pytest.mark.postgres
def test_health_reports_the_database(anonymous: Browser) -> None:
    response = anonymous.get("/api/health")
    assert response.status_code == 200
    assert response.json()["database"] == "reachable"
    assert len(response.headers["x-request-id"]) == 32
    assert "content-security-policy" not in response.headers  # set by the Vercel config


@pytest.mark.postgres
def test_rate_limit_is_120_per_minute_per_address(context: ApiContext, clock: Clock) -> None:
    now = clock()
    clock.offset = now.replace(second=1, microsecond=0) - now  # one window for the test
    context.rate_limit_per_minute = 120
    app: FastAPI = create_app(context)
    with TestClient(app, base_url=ORIGIN) as client:
        statuses = [client.get("/api/catalog").status_code for _ in range(121)]
    assert statuses[:120] == [200] * 120
    assert statuses[120] == 429
    with TestClient(app, base_url=ORIGIN) as client:
        limited = client.get("/api/catalog")
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1


@pytest.mark.postgres
def test_request_logs_hold_route_templates_not_tokens_or_usernames(
    alice: Browser, caplog: pytest.LogCaptureFixture, cms_bytes: bytes
) -> None:
    source = alice.upload(cms_bytes)
    token = alice.post(
        "/api/run-sets",
        json={
            "name": "Logged",
            "sources": [{"signature_form": "cms", "container_id": source["id"]}],
            "mutations": ["M12"],
            "verifiers": ["reference"],
        },
    ).json()
    link = alice.post(f"/api/run-sets/{token['id']}/share-links", json={}).json()["token"]
    with caplog.at_level(logging.INFO, logger="coverage_api.requests"):
        alice.get("/api/shared/run-set", headers={"X-Share-Token": link})
        alice.get(f"/api/containers/{source['id']}")
    formatted = [JsonFormatter().format(record) for record in caplog.records]
    text = "\n".join(formatted)
    assert link not in text
    assert "alice" not in text.lower()
    routes = [json.loads(line)["route"] for line in formatted]
    assert "/api/shared/run-set" in routes
    assert "/api/containers/{container_id}" in routes


@pytest.mark.postgres
def test_unknown_routes_and_methods_use_the_error_shape(anonymous: Browser) -> None:
    missing = anonymous.get("/api/no-such-route")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    wrong = anonymous.client.put("/api/health", headers={"Origin": ORIGIN})
    assert wrong.status_code == 405
    assert wrong.json()["error"]["code"] == "method_not_allowed"


@pytest.mark.postgres
def test_validation_errors_do_not_echo_input(alice: Browser) -> None:
    response = alice.post(
        "/api/mutations", json={"source_container_id": "secret-looking-value", "mutation": "M99"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert "secret-looking-value" not in response.text


@pytest.mark.postgres
def test_unexpected_errors_are_reported_without_details(
    context: ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> dict[str, object]:
        raise RuntimeError("internal detail that must not leak")

    monkeypatch.setattr(context, "adapters", broken)
    with TestClient(create_app(context), base_url=ORIGIN, raise_server_exceptions=False) as client:
        response = client.get("/api/verifiers")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "internal detail" not in response.text

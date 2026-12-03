"""Health, rate limit, logs, error shape and the OpenAPI schema."""

import json
import logging
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from coverage_api import openapi
from coverage_api.app import create_app
from coverage_api.context import ApiContext
from coverage_api.logs import JsonFormatter
from coverage_api.middleware import client_address
from coverage_api.testing import PUBLIC_URL, Browser


def test_client_address_honours_trusted_header_only_when_configured() -> None:
    scope: dict[str, Any] = {
        "client": ("127.0.0.1", 12345),
        "headers": [(b"x-real-ip", b"203.0.113.9, 10.0.0.1")],
    }
    assert client_address(scope, None) == "127.0.0.1"
    assert client_address(scope, "x-real-ip") == "203.0.113.9"


def test_json_log_lines_carry_extra_fields_only() -> None:
    record = logging.makeLogRecord(
        {"name": "coverage_api.requests", "levelname": "INFO", "msg": "request", "status": 200}
    )
    line = json.loads(JsonFormatter().format(record))
    assert line["event"] == "request"
    assert line["status"] == 200
    assert set(line) == {"time", "level", "logger", "event", "status"}


def test_openapi_has_stable_unique_operation_ids_and_typed_responses() -> None:
    schema = openapi.build_schema()
    operations = [
        (method, path, operation)
        for path, item in schema["paths"].items()
        for method, operation in item.items()
    ]
    ids = [operation["operationId"] for _, _, operation in operations]
    assert len(ids) == len(set(ids)) == 77
    assert all(re.fullmatch(r"[a-z][A-Za-z]+", value) for value in ids)
    assert all(path.startswith("/api/") for _, path, _ in operations)
    assert all(not path.startswith("/api/storage/local/") for _, path, _ in operations)
    for method, path, operation in operations:
        success = next(
            code for code in operation["responses"] if code.startswith("2") or code == "302"
        )
        content = operation["responses"][success].get("content", {})
        if "application/json" in content:
            assert (
                "$ref" in json.dumps(content["application/json"]["schema"])
                or content["application/json"]["schema"]
            ), f"{method} {path} has an untyped JSON response"
        assert "401" in operation["responses"] or path in {
            "/api/health",
        }, f"{method} {path} documents no error response"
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
    assert "content-security-policy" not in response.headers  # Vercel web headers set CSP


@pytest.mark.postgres
def test_rate_limit_is_120_per_minute_per_address(context: ApiContext) -> None:
    context.rate_limit_per_minute = 120
    app: FastAPI = create_app(context)
    with TestClient(app, base_url=PUBLIC_URL) as client:
        statuses = [client.get("/api/catalog").status_code for _ in range(121)]
    assert statuses[:120] == [200] * 120
    assert statuses[120] == 429
    with TestClient(app, base_url=PUBLIC_URL) as client:
        limited = client.get("/api/catalog")
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1


@pytest.mark.postgres
def test_request_logs_hold_route_templates_not_tokens_or_emails(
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
        alice.get("/api/shared/run-set", params={"token": link})
        alice.get(f"/api/containers/{source['id']}")
    formatted = [JsonFormatter().format(record) for record in caplog.records]
    text = "\n".join(formatted)
    assert link not in text
    assert "fixture@example.test" not in text
    routes = [json.loads(line)["route"] for line in formatted]
    assert "/api/shared/run-set" in routes
    assert "/api/containers/{container_id}" in routes


@pytest.mark.postgres
def test_unknown_routes_and_methods_use_the_error_shape(anonymous: Browser) -> None:
    missing = anonymous.get("/api/no-such-route")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    wrong = anonymous.client.put("/api/health", headers={"Origin": PUBLIC_URL})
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
    with TestClient(
        create_app(context), base_url=PUBLIC_URL, raise_server_exceptions=False
    ) as client:
        response = client.get("/api/verifiers")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "internal detail" not in response.text

"""ASGI middleware: request log, per-address rate limit and the Origin check.

Security headers (CSP, HSTS, frame and referrer policies) are set by the
deployment (the root vercel.json) and are not repeated here. The web and the
api share one origin, so there is no CORS handling.
"""

import logging
import time
import uuid
from collections.abc import Callable
from typing import Any

import anyio.to_thread
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from coverage_api.cookies import SESSION_COOKIE, Cookies
from coverage_api.errors import error_response
from coverage_db import rate_limit

logger = logging.getLogger("coverage_api.requests")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
REFRESH_STATE_KEY = "coverage_refresh_session"


def _is_api(scope: Scope) -> bool:
    path = str(scope.get("path", ""))
    return path == "/api" or path.startswith("/api/")


def _route_template(scope: Scope) -> str:
    route = scope.get("route")
    template = getattr(route, "path_format", None) or getattr(route, "path", None)
    return str(template) if template else "unmatched"


def _header(scope: Scope, name: str) -> str | None:
    wanted = name.lower().encode("latin-1")
    for key, value in scope.get("headers", []):
        if key.lower() == wanted:
            return str(value.decode("latin-1"))
    return None


def client_address(scope: Scope, trusted_header: str | None) -> str:
    """The client address: the platform's header when configured, else the socket peer.

    On Vercel the platform sets `x-real-ip` (and overwrites `x-forwarded-for`),
    so that header is trusted there and nowhere else; locally the peer address
    of the socket is used and client-supplied headers are ignored.
    """
    if trusted_header:
        value = _header(scope, trusted_header)
        if value:
            first = value.split(",", 1)[0].strip()
            if first:
                return first[:64]
    client = scope.get("client")
    return str(client[0]) if client else "unknown"


def _sets_session_cookie(headers: list[tuple[bytes, bytes]]) -> bool:
    """Whether the response itself sets or clears the session cookie (sign-in, sign-out)."""
    prefix = f"{SESSION_COOKIE}=".encode("latin-1")
    return any(
        name.lower() == b"set-cookie" and value.lstrip().startswith(prefix)
        for name, value in headers
    )


class RequestLogMiddleware:
    """Gives each request an id, renews refreshed session cookies, logs one line per request.

    The log line holds the method, route template, status and duration; never
    the raw path, the query string, cookies or the client address.
    """

    def __init__(self, app: ASGIApp, cookies: Cookies) -> None:
        self.app = app
        self.cookies = cookies

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        started = time.monotonic()
        status: dict[str, int] = {"code": 500}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = int(message["status"])
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                state: dict[str, Any] = scope.get("state", {})
                refresh = state.get(REFRESH_STATE_KEY)
                if (
                    isinstance(refresh, tuple)
                    and len(refresh) == 2
                    and not _sets_session_cookie(headers)
                ):
                    headers.extend(self.cookies.session_headers(str(refresh[0]), str(refresh[1])))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            logger.info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": scope.get("method"),
                    "route": _route_template(scope),
                    "status": status["code"],
                    "duration_ms": int((time.monotonic() - started) * 1000),
                },
            )


class ContentTooLargeMiddleware:
    """Turns the plain-text 413 of the body size limit into the API's JSON error shape."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        replaced = False

        async def send_wrapper(message: Message) -> None:
            nonlocal replaced
            if replaced:
                return
            if message["type"] == "http.response.start" and message["status"] == 413:
                content_type = dict(message.get("headers", [])).get(b"content-type", b"")
                if content_type.startswith(b"text/plain"):
                    replaced = True
                    response = error_response(
                        413,
                        "request_too_large",
                        "Sending the request failed: the request body is larger than allowed.",
                    )
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 413,
                            "headers": response.raw_headers,
                        }
                    )
                    await send({"type": "http.response.body", "body": response.body})
                    return
            await send(message)

        await self.app(scope, receive, send_wrapper)


class DatabaseRateLimiter:
    """120 requests per address per minute, counted in PostgreSQL (shared by all instances)."""

    def __init__(self, engine: Engine, key: bytes, limit: int, clock: Callable[[], Any]) -> None:
        self.engine = engine
        self.key = key
        self.limit = limit
        self.clock = clock

    def hit(self, address: str) -> int | None:
        """Count one request; None when allowed, else the seconds until the window resets.

        If the database cannot be reached the request is let through: the
        route will report the failure itself, and an outage must not look
        like a rate limit.
        """
        try:
            with Session(self.engine) as session:
                bucket = rate_limit.bucket_for(address)  # an IPv6 client counts by its /64
                decision = rate_limit.hit(
                    session, rate_limit.address_hash(bucket, self.key), self.clock(), self.limit
                )
                session.commit()
        except SQLAlchemyError:
            logger.warning("rate_limit_unavailable", extra={"event": "rate_limit_unavailable"})
            return None
        return None if decision.allowed else decision.retry_after_seconds


class RateLimitMiddleware:
    """Applies the per-address limit to every /api request (PRD section 9)."""

    def __init__(
        self, app: ASGIApp, limiter: DatabaseRateLimiter, trusted_header: str | None
    ) -> None:
        self.app = app
        self.limiter = limiter
        self.trusted_header = trusted_header

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _is_api(scope):
            await self.app(scope, receive, send)
            return
        address = client_address(scope, self.trusted_header)
        retry_after = await anyio.to_thread.run_sync(self.limiter.hit, address)
        if retry_after is None:
            await self.app(scope, receive, send)
            return
        response = error_response(
            429,
            "rate_limited",
            f"Rate limit reached: {self.limiter.limit} requests per minute from one address. "
            "Wait a minute and retry.",
            headers={"Retry-After": str(int(retry_after))},
        )
        await response(scope, receive, send)


class OriginCheckMiddleware:
    """State-changing requests to /api must carry an Origin equal to COVERAGE_PUBLIC_URL.

    A missing Origin is refused too: browsers send Origin on every POST, PUT,
    PATCH and DELETE. Requests to the internal endpoints come from Supabase
    pg_cron, not a browser; they are authorized by their secret header instead
    and are not subject to this check. No other client writes through the API:
    the command-line tool uses coverage_core directly, and the tests send the
    header explicitly.
    """

    def __init__(self, app: ASGIApp, allowed_origin: str) -> None:
        self.app = app
        self.allowed_origin = allowed_origin.encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = str(scope.get("path", ""))
        if (
            scope["type"] != "http"
            or scope.get("method") in SAFE_METHODS
            or not _is_api(scope)
            or path.startswith("/api/internal/")
        ):
            await self.app(scope, receive, send)
            return
        origins = [value for name, value in scope.get("headers", []) if name == b"origin"]
        if len(origins) == 1 and origins[0].lower() == self.allowed_origin:
            await self.app(scope, receive, send)
            return
        response = error_response(
            403, "origin_mismatch", "Request check failed: the request did not come from this site."
        )
        await response(scope, receive, send)

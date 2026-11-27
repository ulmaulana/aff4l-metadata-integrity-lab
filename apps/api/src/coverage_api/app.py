"""The FastAPI application factory.

Run in production as `uvicorn coverage_api.main:app --workers 1` behind Caddy
with `--proxy-headers --forwarded-allow-ips 127.0.0.1`, at https://api.<domain>
(docs/adr/0005-hosting.md). The web app at COVERAGE_WEB_ORIGIN is the only
CORS origin, with credentials. The per-IP rate limit is kept in process
memory: one Uvicorn worker process enforces 120 requests per minute exactly;
with N worker processes a client could reach N times that.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from coverage_api import __version__
from coverage_api.context import ApiContext
from coverage_api.errors import install_handlers
from coverage_api.middleware import (
    ContentTooLargeMiddleware,
    OriginCheckMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    RequestLogMiddleware,
)
from coverage_api.routes import (
    account,
    admin,
    auth,
    containers,
    demo,
    health,
    mutations,
    reference,
    run_sets,
    runs,
    shared,
)
from coverage_api.routes.common import JSON_BODY_LIMIT
from coverage_db.settings import get_api_settings

DESCRIPTION = (
    "HTTP API of AFF4-L Coverage Lab: build and upload AFF4-L v1.0 Alpha evidence "
    "containers, apply one mutation at a time, run verifiers and read the coverage "
    'matrix. Errors are JSON objects `{"error": {"code", "message", "details"}}`. '
    "State-changing requests need the session cookie, the `X-CSRF-Token` header and an "
    "`Origin` header equal to the site's public URL."
)


CORS_METHODS = ("GET", "POST", "DELETE")
CORS_HEADERS = ("Content-Type", "X-CSRF-Token")
CORS_EXPOSED_HEADERS = ("Content-Disposition", "Retry-After", "X-Request-ID")


def create_app(context: ApiContext | None = None) -> FastAPI:
    """Build the API. Without a context, settings come from the environment."""
    resolved = context or ApiContext.from_settings(get_api_settings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved.storage.ensure_root()
        yield
        resolved.engine.dispose()

    app = FastAPI(
        title="AFF4-L Coverage Lab API",
        version=__version__,
        description=DESCRIPTION,
        openapi_url="/api/openapi.json",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.context = resolved
    install_handlers(app)
    for module in (
        health,
        auth,
        account,
        reference,
        containers,
        mutations,
        runs,
        run_sets,
        shared,
        demo,
        admin,
    ):
        # Request bodies are limited to 1 MiB; upload routes raise their own limit.
        app.include_router(module.router, max_body_size=JSON_BODY_LIMIT)
    # Added innermost first. Outermost to innermost: request log, CORS (so refusals
    # below still carry CORS headers for the web origin), rate limit, Origin check,
    # the JSON form of the body-limit response, then the routes.
    app.add_middleware(ContentTooLargeMiddleware)
    app.add_middleware(OriginCheckMiddleware, allowed_origin=resolved.settings.web_origin)
    app.add_middleware(RateLimitMiddleware, limiter=RateLimiter(resolved.rate_limit_per_minute))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[resolved.settings.web_origin],
        allow_credentials=True,
        allow_methods=list(CORS_METHODS),
        allow_headers=list(CORS_HEADERS),
        expose_headers=list(CORS_EXPOSED_HEADERS),
        max_age=600,
    )
    app.add_middleware(RequestLogMiddleware, cookies=resolved.cookies)
    return app

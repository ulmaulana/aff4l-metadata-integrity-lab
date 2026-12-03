"""The FastAPI application factory.

Deployed as a Vercel Python 3.13 function serving `/api/*` on the same origin
as `apps/web` (`COVERAGE_PUBLIC_URL`, docs/adr/0005-hosting.md). Because web
and api share one origin, no CORS middleware is installed. Per-address rate
limits are counted in PostgreSQL (`coverage_db.rate_limit`) so all serverless
instances enforce the 120 requests per minute limit together.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from coverage_api import __version__
from coverage_api.context import ApiContext
from coverage_api.errors import install_handlers
from coverage_api.middleware import (
    ContentTooLargeMiddleware,
    DatabaseRateLimiter,
    OriginCheckMiddleware,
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
    internal,
    local_storage,
    mutations,
    reference,
    run_sets,
    runs,
    shared,
)
from coverage_api.routes.common import JSON_BODY_LIMIT
from coverage_db.settings import get_api_settings
from coverage_db.storage import LocalObjectStore

DESCRIPTION = (
    "HTTP API of AFF4-L Coverage Lab: build and upload AFF4-L v1.0 Alpha evidence "
    "containers, apply one mutation at a time, run verifiers and read the coverage "
    'matrix. Errors are JSON objects `{"error": {"code", "message", "details"}}`. '
    "State-changing requests need the session cookie, the `X-CSRF-Token` header and an "
    "`Origin` header equal to the site's public URL."
)


def create_app(context: ApiContext | None = None) -> FastAPI:
    """Build the API. Without a context, settings come from the environment."""
    resolved = context or ApiContext.from_settings(get_api_settings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if isinstance(resolved.store, LocalObjectStore):
            resolved.store.ensure_root()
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
        internal,
    ):
        # Request bodies are limited to 1 MiB; upload and import routes raise their own limit.
        app.include_router(module.router, max_body_size=JSON_BODY_LIMIT)
    if isinstance(resolved.store, LocalObjectStore):
        app.include_router(local_storage.router)
    # Added innermost first. Outermost to innermost: request log, rate limit,
    # Origin check, the JSON form of the body-limit response, then the routes.
    app.add_middleware(ContentTooLargeMiddleware)
    app.add_middleware(OriginCheckMiddleware, allowed_origin=resolved.settings.public_url)
    app.add_middleware(
        RateLimitMiddleware,
        limiter=DatabaseRateLimiter(
            resolved.engine,
            resolved.rate_limit_key,
            resolved.rate_limit_per_minute,
            resolved.clock,
        ),
        trusted_header=resolved.settings.trusted_ip_header,
    )
    app.add_middleware(RequestLogMiddleware, cookies=resolved.cookies)
    return app

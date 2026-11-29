"""The FastAPI application factory.

On Vercel the api is a Python 3.13 function that serves /api/* on the same
origin as the web (docs/adr/0005-hosting.md); locally it runs as
`uvicorn coverage_api.main:app`. Creating the app opens no connection.

Middleware, outermost first: request log, per-address rate limit (counted in
PostgreSQL, so it holds across function instances), Origin check, the JSON
form of the body-limit response, then the routes. There is no CORS: the web
and the api share one origin.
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
    mutations,
    reference,
    run_sets,
    runs,
    shared,
    storage_local,
)
from coverage_api.routes.common import JSON_BODY_LIMIT
from coverage_db.settings import get_api_settings
from coverage_db.storage import LocalObjectStore

DESCRIPTION = (
    "HTTP API of AFF4-L Coverage Lab: build and upload AFF4-L v1.0 Alpha evidence "
    "containers, apply one mutation at a time, run verifiers and read the coverage "
    'matrix. Errors are JSON objects `{"error": {"code", "message", "details"}}`. '
    "State-changing requests need the session cookie, the `X-CSRF-Token` header and an "
    "`Origin` header equal to the site's public URL. Registration and sign-in have no "
    "session yet: their `X-CSRF-Token` repeats the `coverage_csrf` cookie that `GET /api/me` "
    "sets. Accounts are local (username and password). Files go to and from storage "
    "through short-lived signed URLs."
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
        storage_local,
    ):
        # Request bodies are limited to 1 MiB; routes that take more raise their own limit.
        app.include_router(module.router, max_body_size=JSON_BODY_LIMIT)
    # Added innermost first.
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

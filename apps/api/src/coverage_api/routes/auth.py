"""Sign-in with GitHub or Google, sign-out, and the current account (PRD F1).

The web app sends the browser to `/api/auth/{provider}/login?next=<path>` on
the api host. The provider calls back to
`${COVERAGE_PUBLIC_URL}/api/auth/{provider}/callback`, also on the api host,
which then redirects to `${COVERAGE_WEB_ORIGIN}<path>`; only a same-site path
is accepted, never a URL. A failed sign-in redirects to
`${COVERAGE_WEB_ORIGIN}/?sign_in_error=<code>` with one of: `cancelled`,
`state_mismatch`, `provider_error`, `invalid_id_token`, `account_deleted`,
`account_suspended`.
"""

import logging
from enum import StrEnum
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse

from coverage_api import schemas
from coverage_api.cookies import OAUTH_STATE_COOKIE, SESSION_COOKIE, Cookies
from coverage_api.errors import COMMON_RESPONSES, ApiError
from coverage_api.oauth import (
    OAuthFlowError,
    authorization_url,
    complete_sign_in,
    configured_providers,
    new_flow_secrets,
)
from coverage_api.security import AnyPrincipal, Context, DbSession, OptionalPrincipal
from coverage_api.views import user_out
from coverage_db.accounts import (
    AccountUnavailable,
    consume_oauth_state,
    create_oauth_state,
    create_session,
    revoke_session,
    revoke_user_sessions,
    role_for,
    upsert_oauth_user,
)
from coverage_db.audit import record_event
from coverage_db.enums import AuditAction, OAuthProvider
from coverage_db.tokens import tokens_equal

logger = logging.getLogger("coverage_api.auth")

router = APIRouter(prefix="/api", tags=["auth"], responses=COMMON_RESPONSES)

MAX_NEXT_PATH = 512
REDIRECT_RESPONSES: dict[int | str, dict[str, object]] = {
    302: {"description": "Redirect to the provider or back to the web app"}
}


class SignInProvider(StrEnum):
    GITHUB = "github"
    GOOGLE = "google"


def safe_next_path(value: str | None) -> str:
    """A same-site path to return to after sign-in; anything else becomes `/`."""
    if (
        not value
        or len(value) > MAX_NEXT_PATH
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or value.startswith("/api")
        or any(ord(character) < 0x21 for character in value)
    ):
        return "/"
    return value


def _redirect_uri(public_url: str, provider: SignInProvider) -> str:
    return f"{public_url}/api/auth/{provider.value}/callback"


def _failure(web_origin: str, cookies: Cookies, code: str) -> RedirectResponse:
    query = urlencode({"sign_in_error": code})
    response = RedirectResponse(f"{web_origin}/?{query}", status_code=302)
    cookies.clear_oauth_state(response)
    return response


@router.get(
    "/auth/providers", operation_id="listSignInProviders", response_model=schemas.ProvidersOut
)
def list_sign_in_providers(context: Context) -> schemas.ProvidersOut:
    return schemas.ProvidersOut(
        providers=[
            schemas.ProviderOut(
                provider=config.provider,
                display_name=config.display_name,
                login_path=f"/api/auth/{config.provider.value}/login",
            )
            for config in configured_providers(context.settings).values()
        ]
    )


@router.get(
    "/auth/{provider}/login",
    operation_id="startSignIn",
    response_class=RedirectResponse,
    status_code=302,
    responses=REDIRECT_RESPONSES,
)
def start_sign_in(
    provider: SignInProvider,
    db: DbSession,
    context: Context,
    next: Annotated[str | None, Query(max_length=MAX_NEXT_PATH)] = None,
) -> RedirectResponse:
    config = configured_providers(context.settings).get(OAuthProvider(provider.value))
    if config is None:
        raise ApiError(404, "provider_not_configured", "Sign-in with this provider is not set up.")
    flow = new_flow_secrets()
    state = create_oauth_state(
        db,
        provider=config.provider,
        code_verifier=flow.code_verifier,
        nonce=flow.nonce,
        next_path=safe_next_path(next),
        now=context.now(),
    )
    url = authorization_url(
        config, _redirect_uri(context.settings.public_url, provider), state, flow
    )
    db.commit()
    response = RedirectResponse(url, status_code=302)
    context.cookies.set_oauth_state(response, state)
    return response


@router.get(
    "/auth/{provider}/callback",
    operation_id="completeSignIn",
    response_class=RedirectResponse,
    status_code=302,
    responses=REDIRECT_RESPONSES,
)
def complete_sign_in_route(
    provider: SignInProvider,
    request: Request,
    db: DbSession,
    context: Context,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    state: Annotated[str | None, Query(max_length=256)] = None,
    error: Annotated[str | None, Query(max_length=256)] = None,
) -> RedirectResponse:
    def failure(code: str) -> RedirectResponse:
        return _failure(context.settings.web_origin, context.cookies, code)

    config = configured_providers(context.settings).get(OAuthProvider(provider.value))
    if config is None:
        return failure("provider_error")
    if error:
        return failure("cancelled" if error == "access_denied" else "provider_error")
    cookie_state = request.cookies.get(OAUTH_STATE_COOKIE, "")
    if not code or not state or not cookie_state or not tokens_equal(state, cookie_state):
        return failure("state_mismatch")
    now = context.now()
    pending = consume_oauth_state(db, provider=config.provider, state=state, now=now)
    db.commit()  # the state is used up whatever happens next
    if pending is None:
        return failure("state_mismatch")
    try:
        identity = complete_sign_in(
            config,
            redirect_uri=_redirect_uri(context.settings.public_url, provider),
            code=code,
            code_verifier=pending.code_verifier,
            nonce=pending.nonce,
            now=now,
            transport=context.oauth_transport,
        )
    except OAuthFlowError as problem:
        logger.warning("sign_in_failed", extra={"provider": provider.value, "code": problem.code})
        return failure(problem.code)
    try:
        user = upsert_oauth_user(
            db,
            provider=identity.provider,
            subject=identity.subject,
            display_name=identity.display_name,
            email=identity.email,
            role=role_for(identity.provider, identity.subject, context.settings.admin_subject_set),
            now=now,
        )
    except AccountUnavailable:
        db.rollback()
        return failure("account_deleted")
    if user.suspended_at is not None:
        db.rollback()
        return failure("account_suspended")
    issued = create_session(db, user.id, now)
    record_event(
        db,
        AuditAction.SIGN_IN,
        actor_id=user.id,
        now=now,
        target_type="user",
        target_id=user.id,
        details={"provider": provider.value},
    )
    db.commit()
    response = RedirectResponse(
        f"{context.settings.web_origin}{safe_next_path(pending.next_path)}", status_code=302
    )
    context.cookies.clear_oauth_state(response)
    context.cookies.set_session(response, issued.token, issued.csrf_token)
    return response


@router.post("/auth/logout", operation_id="signOut", response_model=schemas.SignOutOut)
def sign_out(
    request: Request, response: Response, principal: AnyPrincipal, db: DbSession, context: Context
) -> schemas.SignOutOut:
    token = request.cookies.get(SESSION_COOKIE, "")
    revoke_session(db, token)
    record_event(db, AuditAction.SIGN_OUT, actor_id=principal.user.id, now=context.now())
    db.commit()
    context.cookies.clear_session(response)
    return schemas.SignOutOut(signed_out=True, sessions_ended=1)


@router.post(
    "/auth/logout-everywhere",
    operation_id="signOutEverywhere",
    response_model=schemas.SignOutOut,
)
def sign_out_everywhere(
    response: Response, principal: AnyPrincipal, db: DbSession, context: Context
) -> schemas.SignOutOut:
    ended = revoke_user_sessions(db, principal.user.id)
    record_event(
        db,
        AuditAction.SIGN_OUT_EVERYWHERE,
        actor_id=principal.user.id,
        now=context.now(),
        details={"sessions": ended},
    )
    db.commit()
    context.cookies.clear_session(response)
    return schemas.SignOutOut(signed_out=True, sessions_ended=ended)


@router.get("/me", operation_id="getMe", response_model=schemas.MeOut)
def get_me(response: Response, principal: OptionalPrincipal, context: Context) -> schemas.MeOut:
    """The signed-in account, or `signed_in: false`.

    Also returns the CSRF token (and renews its cookie) for browsers that do
    not let the web app read the api's `coverage_csrf` cookie. Only the web
    origin can read this response (CORS).
    """
    if principal is None:
        return schemas.MeOut(signed_in=False, user=None, csrf_token=None)
    context.cookies.set_csrf(response, principal.session.csrf_token)
    return schemas.MeOut(
        signed_in=True,
        user=user_out(principal.user, is_admin=principal.is_admin),
        csrf_token=principal.session.csrf_token,
    )

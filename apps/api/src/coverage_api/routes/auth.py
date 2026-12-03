"""Sign-in with GitHub or Google, sign-out, and the current account (PRD F1).

The web app and the api share one origin (`COVERAGE_PUBLIC_URL`). The browser
navigates to `/api/auth/{provider}/login?next=<path>`, the provider calls back
to `${COVERAGE_PUBLIC_URL}/api/auth/{provider}/callback`, and the callback
redirects to `${COVERAGE_PUBLIC_URL}<path>`; only a same-site path is accepted,
never a URL. A failed sign-in redirects to
`${COVERAGE_PUBLIC_URL}/?sign_in_error=<code>` with one of: `cancelled`,
`state_mismatch`, `provider_error`, `invalid_id_token`, `account_deleted`,
`account_suspended`.
"""

import logging
from enum import StrEnum
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from coverage_api import schemas
from coverage_api.context import ApiContext
from coverage_api.cookies import CSRF_COOKIE, OAUTH_STATE_COOKIE, SESSION_COOKIE, Cookies
from coverage_api.errors import COMMON_RESPONSES, ApiError, ErrorResponse
from coverage_api.middleware import client_address
from coverage_api.oauth import (
    OAuthFlowError,
    authorization_url,
    complete_sign_in,
    configured_providers,
    new_flow_secrets,
)
from coverage_api.security import (
    AnyPrincipal,
    Context,
    DbSession,
    OptionalPrincipal,
    require_form_csrf,
)
from coverage_api.throttle import (
    count_password_attempt,
    count_registration,
    give_back,
    too_many_attempts,
)
from coverage_api.views import user_out
from coverage_db.accounts import (
    AccountUnavailable,
    consume_oauth_state,
    create_local_user,
    create_oauth_state,
    create_session,
    get_user_by_username,
    revoke_session,
    revoke_user_sessions,
    role_for,
    upgrade_password_hash,
    upsert_oauth_user,
)
from coverage_db.audit import record_event
from coverage_db.credentials import (
    USERNAME_MAX,
    canonical_username,
    check_password,
    display_name_for,
    hash_password,
    needs_rehash,
    new_password,
    new_username,
    sign_in_password,
)
from coverage_db.enums import AuditAction, OAuthProvider, Role
from coverage_db.models import User
from coverage_db.tokens import new_token, tokens_equal

logger = logging.getLogger("coverage_api.auth")

router = APIRouter(prefix="/api", tags=["auth"], responses=COMMON_RESPONSES)

MAX_NEXT_PATH = 512
THROTTLE_KEY_LENGTH = 4 * USERNAME_MAX
REDIRECT_RESPONSES: dict[int | str, dict[str, object]] = {
    302: {"description": "Redirect to the provider or back to the web app"}
}
REGISTER_RESPONSES: dict[int | str, dict[str, object]] = {
    409: {"model": ErrorResponse, "description": "The username is taken"},
}


def _address(request: Request, context: ApiContext) -> str:
    return client_address(request.scope, context.settings.trusted_ip_header)


def _is_admin_user(user: User, context: ApiContext) -> bool:
    return (
        user.role is Role.ADMIN
        or (user.provider, user.subject) in context.settings.admin_subject_set
    )


def _signed_in_local(
    request: Request, response: Response, db: Session, context: ApiContext, user: User
) -> schemas.MeOut:
    """Issue a new session for a local account, ending the one the browser presented."""
    presented = request.cookies.get(SESSION_COOKIE)
    if presented:
        revoke_session(db, presented)
    issued = create_session(db, user.id, context.now())
    db.commit()
    context.cookies.set_session(response, issued.token, issued.csrf_token)
    return schemas.MeOut(
        signed_in=True,
        user=user_out(user, is_admin=_is_admin_user(user, context)),
    )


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


def _failure(public_url: str, cookies: Cookies, code: str) -> RedirectResponse:
    query = urlencode({"sign_in_error": code})
    response = RedirectResponse(f"{public_url}/?{query}", status_code=302)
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
        return _failure(context.settings.public_url, context.cookies, code)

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
        f"{context.settings.public_url}{safe_next_path(pending.next_path)}", status_code=302
    )
    context.cookies.clear_oauth_state(response)
    context.cookies.set_session(response, issued.token, issued.csrf_token)
    return response


@router.post(
    "/auth/register",
    operation_id="register",
    response_model=schemas.MeOut,
    status_code=201,
    responses=REGISTER_RESPONSES,
    dependencies=[Depends(require_form_csrf)],
)
def register(
    body: schemas.RegisterIn,
    request: Request,
    response: Response,
    db: DbSession,
    context: Context,
) -> schemas.MeOut:
    """Create a local username/password account and sign it in."""
    username = new_username(body.username)
    password = new_password(body.password.get_secret_value(), username)
    display_name = display_name_for(body.display_name, username)
    now = context.now()
    counted = count_registration(
        db, context.rate_limit_key, _address(request, context), now, context.auth_limits
    )
    db.commit()
    if not counted.allowed:
        raise too_many_attempts(counted, "Registration")
    role = role_for(OAuthProvider.LOCAL, username, context.settings.admin_subject_set)
    user = create_local_user(
        db,
        username=username,
        display_name=display_name,
        password_hash=hash_password(password),
        role=role,
        now=now,
    )
    if user is None:
        db.rollback()
        raise ApiError(
            409, "username_taken", "Registration failed: this username is taken. Choose another."
        )
    record_event(
        db,
        AuditAction.REGISTER,
        actor_id=user.id,
        now=now,
        target_type="user",
        target_id=user.id,
        details={"provider": OAuthProvider.LOCAL.value},
    )
    return _signed_in_local(request, response, db, context, user)


@router.post(
    "/auth/login",
    operation_id="signIn",
    response_model=schemas.MeOut,
    dependencies=[Depends(require_form_csrf)],
)
def sign_in_local(
    body: schemas.LoginIn,
    request: Request,
    response: Response,
    db: DbSession,
    context: Context,
) -> schemas.MeOut:
    """Sign in with a local username and password."""
    now = context.now()
    throttle_name = body.username.strip().lower()[:THROTTLE_KEY_LENGTH]
    counted = count_password_attempt(
        db,
        context.rate_limit_key,
        username=throttle_name,
        address=_address(request, context),
        now=now,
        limits=context.auth_limits,
    )
    db.commit()
    if not counted.allowed:
        raise too_many_attempts(counted, "Sign-in")
    username = canonical_username(body.username)
    password = sign_in_password(body.password.get_secret_value())
    user = get_user_by_username(db, username) if username is not None else None
    stored_hash = (
        user.password_hash
        if user is not None
        and user.deleted_at is None
        and user.provider is not OAuthProvider.SYSTEM
        else None
    )
    if not check_password(password, stored_hash) or user is None or password is None:
        raise ApiError(
            401,
            "invalid_credentials",
            "Sign-in failed: the username or the password is not correct.",
        )
    give_back(db, counted)
    if stored_hash is not None and needs_rehash(stored_hash):
        upgrade_password_hash(db, user.id, hash_password(password))
    record_event(
        db,
        AuditAction.SIGN_IN,
        actor_id=user.id,
        now=now,
        target_type="user",
        target_id=user.id,
        details={"provider": OAuthProvider.LOCAL.value},
    )
    return _signed_in_local(request, response, db, context, user)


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
def get_me(
    request: Request, response: Response, principal: OptionalPrincipal, context: Context
) -> schemas.MeOut:
    """The signed-in account, or `signed_in: false`.

    Signed in, renews the `coverage_csrf` cookie. Signed out, issues a CSRF
    cookie (if missing) so the registration and sign-in forms can submit.
    """
    if principal is None:
        if not request.cookies.get(CSRF_COOKIE):
            context.cookies.set_csrf(response, new_token())
        return schemas.MeOut(signed_in=False, user=None)
    context.cookies.set_csrf(response, principal.session.csrf_token)
    return schemas.MeOut(
        signed_in=True,
        user=user_out(principal.user, is_admin=principal.is_admin),
    )

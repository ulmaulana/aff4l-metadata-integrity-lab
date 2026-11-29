"""Registration, sign-in, sign-out and the current account (PRD F1, ADR 0007).

Accounts are local: a username and a password, stored only as an Argon2id
hash (coverage_db.credentials). No email is collected; the operator resets a
forgotten password with `python -m coverage_api.manage reset-password`.

The web app first calls `GET /api/me`, which gives a signed-out browser the
`coverage_csrf` cookie; registration and sign-in send it back in the
`X-CSRF-Token` header (double submit) together with the site's Origin. Both
issue a new session and end the one the browser presented, if any.

Sign-in answers 401 `invalid_credentials` alike for an unknown username, a
wrong password, the system account, an account awaiting deletion and an
account without a password (migrated from OAuth), after the same Argon2id
work. Suspended accounts may sign in, to export their data or delete the
account. Throttles are described in coverage_api.throttle. Passwords are
never logged, stored in clear, written to the audit log or returned.
"""

import logging
from typing import Final

from fastapi import APIRouter, Depends, Request, Response
from sqlmodel import Session

from coverage_api import schemas
from coverage_api.context import ApiContext
from coverage_api.cookies import CSRF_COOKIE, SESSION_COOKIE
from coverage_api.errors import COMMON_RESPONSES, ApiError, ErrorResponse
from coverage_api.middleware import client_address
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
    create_session,
    create_user,
    get_user_by_username,
    lock_user,
    revoke_session,
    revoke_user_sessions,
    upgrade_password_hash,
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
from coverage_db.enums import AuditAction
from coverage_db.models import User
from coverage_db.tokens import new_token

logger = logging.getLogger("coverage_api.auth")

router = APIRouter(prefix="/api", tags=["auth"], responses=COMMON_RESPONSES)

THROTTLE_KEY_LENGTH: Final = 4 * USERNAME_MAX
"""Characters of a given username that the per-username counter is keyed by."""

REGISTER_RESPONSES: dict[int | str, dict[str, object]] = {
    409: {"model": ErrorResponse, "description": "The username is taken"},
}


def _address(request: Request, context: ApiContext) -> str:
    return client_address(request.scope, context.settings.trusted_ip_header)


def _signed_in(
    request: Request, response: Response, db: Session, context: ApiContext, user: User
) -> schemas.MeOut:
    """Issue a new session for the account, ending the one the browser presented."""
    presented = request.cookies.get(SESSION_COOKIE)
    if presented:
        revoke_session(db, presented)
    issued = create_session(db, user.id, context.now())
    db.commit()
    context.cookies.set_session(response, issued.token, issued.csrf_token)
    return schemas.MeOut(signed_in=True, user=user_out(user))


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
    """Create an account and sign it in.

    422 codes: `username_invalid`, `username_reserved`, `password_too_short`,
    `password_too_long`, `password_matches_username`, `display_name_invalid`.
    409 `username_taken`. 429 `too_many_attempts` with Retry-After.
    """
    username = new_username(body.username)  # CredentialError: 422 with its code
    password = new_password(body.password.get_secret_value(), username)
    display_name = display_name_for(body.display_name, username)
    now = context.now()
    counted = count_registration(
        db, context.rate_limit_key, _address(request, context), now, context.auth_limits
    )
    db.commit()
    if not counted.allowed:
        raise too_many_attempts(counted, "Registration")
    user = create_user(
        db,
        username=username,
        display_name=display_name,
        password_hash=hash_password(password),
        now=now,
    )
    if user is None:
        db.rollback()
        raise ApiError(
            409, "username_taken", "Registration failed: this username is taken. Choose another."
        )
    record_event(
        db, AuditAction.REGISTER, actor_id=user.id, now=now, target_type="user", target_id=user.id
    )
    return _signed_in(request, response, db, context, user)


@router.post(
    "/auth/login",
    operation_id="signIn",
    response_model=schemas.MeOut,
    dependencies=[Depends(require_form_csrf)],
)
def sign_in(
    body: schemas.SignInIn,
    request: Request,
    response: Response,
    db: DbSession,
    context: Context,
) -> schemas.MeOut:
    """Sign in with a username and password.

    401 `invalid_credentials` for every refused sign-in. 429 `too_many_attempts`
    with Retry-After. Suspended accounts are signed in (`user.suspended`).
    """
    now = context.now()
    username = canonical_username(body.username)
    counted = count_password_attempt(
        db,
        context.rate_limit_key,
        username=username or body.username.strip()[:THROTTLE_KEY_LENGTH].lower(),
        address=_address(request, context),
        now=now,
        limits=context.auth_limits,
    )
    db.commit()
    if not counted.allowed:  # not audited: the throttle bounds the rows failures can add
        raise too_many_attempts(counted, "Sign-in")
    password = sign_in_password(body.password.get_secret_value())
    user = None if username is None else get_user_by_username(db, username)
    stored = None
    if user is not None and not user.is_system and user.deleted_at is None:
        stored = user.password_hash
    # One Argon2id derivation either way: without a usable hash, or with a password
    # too long to match, check_password hashes a throwaway instead.
    valid = check_password(password, stored)
    if valid and user is not None:
        # Lock the account row before the session exists: a password change,
        # reset, deletion or sign-out everywhere that committed while the hash
        # was checked wins, and one that starts later waits for this commit.
        locked = lock_user(db, user.id)
        if locked is None or locked.deleted_at is not None or locked.password_hash != stored:
            valid = False
    if not valid or user is None or password is None or stored is None:
        record_event(
            db,
            AuditAction.SIGN_IN_FAILED,
            actor_id=None,
            now=now,
            details={"reason": "invalid_credentials"},
        )
        db.commit()
        logger.info("sign_in_failed", extra={"event": "sign_in_failed"})
        raise ApiError(
            401, "invalid_credentials", "Sign-in failed: the username or the password is wrong."
        )
    give_back(db, counted)  # a successful attempt does not count towards the throttle
    if needs_rehash(stored):
        upgrade_password_hash(db, user.id, stored, hash_password(password))
    record_event(
        db, AuditAction.SIGN_IN, actor_id=user.id, now=now, target_type="user", target_id=user.id
    )
    return _signed_in(request, response, db, context, user)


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
    lock_user(db, principal.user.id)  # waits for a sign-in in flight, then ends its session too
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

    Signed in, it restores a lost CSRF cookie. Signed out, it sets a CSRF
    cookie (unless one is present) for the registration and sign-in forms.
    """
    if principal is None:
        if not request.cookies.get(CSRF_COOKIE):
            context.cookies.set_csrf(response, new_token())
        return schemas.MeOut(signed_in=False, user=None)
    context.cookies.set_csrf(response, principal.session.csrf_token)
    return schemas.MeOut(signed_in=True, user=user_out(principal.user))

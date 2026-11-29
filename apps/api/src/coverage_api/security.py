"""Authentication and request checks for routes.

Every state-changing request passes three checks, in order:

1. Origin equals COVERAGE_PUBLIC_URL (`OriginCheckMiddleware`, before routing).
2. A live session cookie (401 otherwise).
3. The `X-CSRF-Token` header equals the session's CSRF token (403 otherwise).

Registration and sign-in have no session yet. They pass the Origin check and
a double-submit check instead (`require_form_csrf`): the header must equal
the `coverage_csrf` cookie, which `GET /api/me` sets for a signed-out browser.
A cross-site page can neither read that cookie nor send the Origin.

Suspended accounts may sign in, but may only read /api/me, sign out, export
their data and delete their account (PRD F1). The admin role is the
account's `is_admin` flag, set only with `manage set-admin`, and is read on
every request.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session

from coverage_api.context import ApiContext, get_context, get_db
from coverage_api.cookies import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from coverage_api.errors import ApiError
from coverage_api.middleware import REFRESH_STATE_KEY, SAFE_METHODS
from coverage_db.accounts import resolve_session, touch_session
from coverage_db.models import User, UserSession
from coverage_db.tokens import tokens_equal


@dataclass(frozen=True, slots=True)
class Principal:
    user: User
    session: UserSession

    @property
    def is_admin(self) -> bool:
        return self.user.is_admin

    @property
    def suspended(self) -> bool:
        return self.user.suspended_at is not None


DbSession = Annotated[Session, Depends(get_db)]
Context = Annotated[ApiContext, Depends(get_context)]


def optional_principal(request: Request, db: DbSession, context: Context) -> Principal | None:
    """The signed-in account, or None. Extends the idle expiry as a side effect."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    now = context.now()
    found = resolve_session(db, token, now)
    if found is None:
        return None
    if touch_session(db, found.record, now):
        db.commit()
        setattr(request.state, REFRESH_STATE_KEY, (token, found.record.csrf_token))
    return Principal(user=found.user, session=found.record)


OptionalPrincipal = Annotated[Principal | None, Depends(optional_principal)]


def _csrf_failed() -> ApiError:
    return ApiError(
        403,
        "csrf_failed",
        "Request check failed: the CSRF token is missing or does not match. "
        "Reload the page and try again.",
    )


def _check_csrf(request: Request, principal: Principal) -> None:
    if request.method in SAFE_METHODS:
        return
    sent = request.headers.get(CSRF_HEADER, "")
    if not sent or not tokens_equal(sent, principal.session.csrf_token):
        raise _csrf_failed()


def require_form_csrf(request: Request) -> None:
    """The double-submit check of registration and sign-in: header equals cookie."""
    sent = request.headers.get(CSRF_HEADER, "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not sent or not cookie or not tokens_equal(sent, cookie):
        raise _csrf_failed()


def signed_in_allow_suspended(request: Request, principal: OptionalPrincipal) -> Principal:
    """A signed-in account, suspended or not (sign-out, data export, account deletion)."""
    if principal is None:
        raise ApiError(401, "sign_in_required", "Sign-in required. Sign in to continue.")
    _check_csrf(request, principal)
    return principal


def signed_in(principal: Annotated[Principal, Depends(signed_in_allow_suspended)]) -> Principal:
    """A signed-in account that is not suspended."""
    if principal.suspended:
        raise ApiError(403, "account_suspended", "Account suspended. Contact the project owner.")
    return principal


def admin(principal: Annotated[Principal, Depends(signed_in)]) -> Principal:
    if not principal.is_admin:
        raise ApiError(403, "admin_required", "This page is for the project admin only.")
    return principal


AnyPrincipal = Annotated[Principal, Depends(signed_in_allow_suspended)]
CurrentPrincipal = Annotated[Principal, Depends(signed_in)]
AdminPrincipal = Annotated[Principal, Depends(admin)]

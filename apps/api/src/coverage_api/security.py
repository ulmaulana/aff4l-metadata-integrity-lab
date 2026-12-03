"""Authentication and request checks for routes.

Every state-changing request passes three checks, in order:

1. Origin equals COVERAGE_PUBLIC_URL (`OriginCheckMiddleware`, before routing).
2. A live session cookie (401 otherwise).
3. The `X-CSRF-Token` header equals the session's CSRF token (403 otherwise).

Suspended accounts may only read /api/me and sign out. The admin role comes
from COVERAGE_ADMIN_SUBJECTS and is evaluated on every request.
"""

from dataclasses import dataclass
from typing import Annotated, Final

from fastapi import Depends, Request
from sqlmodel import Session

from coverage_api.context import ApiContext, get_context, get_db
from coverage_api.cookies import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from coverage_api.errors import ApiError
from coverage_api.middleware import REFRESH_STATE_KEY, SAFE_METHODS
from coverage_db.accounts import resolve_session, touch_session
from coverage_db.enums import Role
from coverage_db.models import User, UserSession
from coverage_db.tokens import tokens_equal


@dataclass(frozen=True, slots=True)
class Principal:
    user: User
    session: UserSession
    is_admin: bool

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
    is_admin = (
        found.user.role is Role.ADMIN
        or (found.user.provider, found.user.subject) in context.settings.admin_subject_set
    )
    return Principal(user=found.user, session=found.record, is_admin=is_admin)


OptionalPrincipal = Annotated[Principal | None, Depends(optional_principal)]


def require_form_csrf(request: Request) -> None:
    """Double-submit CSRF check for unauthenticated POST forms (register, sign-in)."""
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get(CSRF_HEADER, "")
    if not cookie or not header or not tokens_equal(cookie, header):
        raise ApiError(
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
        raise ApiError(
            403,
            "csrf_failed",
            "Request check failed: the CSRF token is missing or does not match. "
            "Reload the page and try again.",
        )


def signed_in_allow_suspended(request: Request, principal: OptionalPrincipal) -> Principal:
    """A signed-in account, suspended or not (for /api/me and sign-out)."""
    if principal is None:
        raise ApiError(
            401, "sign_in_required", "Sign-in required. Sign in with GitHub or Google to continue."
        )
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


INTERNAL_SECRET_HEADER: Final = "X-Coverage-Internal-Secret"  # noqa: S105  # header name, not a secret


def require_internal_secret(request: Request, context: Context) -> None:
    """Authorize Supabase pg_cron calls to /api/internal/*; never accepts a user session."""
    configured = context.settings.internal_secret
    if configured is None:
        raise ApiError(
            403,
            "internal_disabled",
            "Internal endpoints are disabled because COVERAGE_INTERNAL_SECRET is not set.",
        )
    sent = request.headers.get(INTERNAL_SECRET_HEADER, "")
    if not sent or not tokens_equal(sent, configured.get_secret_value()):
        raise ApiError(
            403,
            "internal_auth_failed",
            "Request check failed: the internal secret header is missing or does not match.",
        )


AnyPrincipal = Annotated[Principal, Depends(signed_in_allow_suspended)]
CurrentPrincipal = Annotated[Principal, Depends(signed_in)]
AdminPrincipal = Annotated[Principal, Depends(admin)]
InternalAuth = Annotated[None, Depends(require_internal_secret)]

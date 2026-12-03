"""The account page: usage against quota, export my data, delete my account (PRD F1)."""

from fastapi import APIRouter, Request, Response

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError
from coverage_api.middleware import client_address
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.throttle import count_password_attempt, give_back, too_many_attempts
from coverage_api.views import usage_out, user_out
from coverage_db.accounts import (
    create_session,
    export_account,
    mark_for_deletion,
    revoke_session,
    set_user_password,
)
from coverage_db.audit import record_event
from coverage_db.credentials import (
    check_password,
    hash_password,
    new_password,
    sign_in_password,
)
from coverage_db.enums import AuditAction
from coverage_db.erasure import record_erasure
from coverage_db.quotas import usage

router = APIRouter(prefix="/api/account", tags=["account"], responses=COMMON_RESPONSES)

EXPORT_NOTICE = (
    "Every row stored for this account. Container and attachment files are "
    "downloaded separately; stored paths and token hashes are internal and left out."
)


@router.get("", operation_id="getAccount", response_model=schemas.AccountOut)
def get_account(principal: CurrentPrincipal, db: DbSession, context: Context) -> schemas.AccountOut:
    return schemas.AccountOut(
        user=user_out(principal.user, is_admin=principal.is_admin),
        usage=usage_out(usage(db, principal.user.id, context.now()), context.quotas),
    )


@router.get("/export", operation_id="exportAccountData", response_model=schemas.AccountExportOut)
def export_account_data(
    response: Response, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.AccountExportOut:
    now = context.now()
    data = export_account(db, principal.user.id)
    record_event(
        db,
        AuditAction.ACCOUNT_EXPORT,
        actor_id=principal.user.id,
        now=now,
        target_type="user",
        target_id=principal.user.id,
    )
    db.commit()
    response.headers["Content-Disposition"] = 'attachment; filename="coverage-lab-account.json"'
    return schemas.AccountExportOut(generated_at=now, notice=EXPORT_NOTICE, data=data)


@router.post(
    "/password",
    operation_id="changePassword",
    response_model=schemas.PasswordChangeOut,
)
def change_password(
    body: schemas.PasswordChangeIn,
    request: Request,
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.PasswordChangeOut:
    """Change the password for a local account and end every other session."""
    user = principal.user
    if user.username is None or user.password_hash is None:
        raise ApiError(
            409,
            "password_not_available",
            "This account does not use a local password.",
        )
    now = context.now()
    address = client_address(request.scope, context.settings.trusted_ip_header)
    counted = count_password_attempt(
        db,
        context.rate_limit_key,
        username=user.username,
        address=address,
        now=now,
        limits=context.auth_limits,
    )
    db.commit()
    if not counted.allowed:
        raise too_many_attempts(counted, "Password change")
    current = sign_in_password(body.current_password.get_secret_value())
    if not check_password(current, user.password_hash):
        raise ApiError(
            401,
            "current_password_invalid",
            "Changing the password failed: the current password is not correct.",
        )
    give_back(db, counted)
    updated = new_password(body.new_password.get_secret_value(), user.username)
    other_ended = set_user_password(
        db,
        user.id,
        hash_password(updated),
        now,
        keep_session_id=principal.session.id,
    )
    # Rotate the current session cookie as well.
    from coverage_api.cookies import SESSION_COOKIE

    old_token = request.cookies.get(SESSION_COOKIE)
    if old_token:
        revoke_session(db, old_token)
    issued = create_session(db, user.id, now)
    record_event(
        db,
        AuditAction.PASSWORD_CHANGE,
        actor_id=user.id,
        now=now,
        target_type="user",
        target_id=user.id,
        details={"other_sessions_ended": other_ended},
    )
    db.commit()
    context.cookies.set_session(response, issued.token, issued.csrf_token)
    return schemas.PasswordChangeOut(password_changed=True, other_sessions_ended=other_ended)


@router.delete("", operation_id="deleteAccount", response_model=schemas.DeletionOut)
def delete_account(
    response: Response, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.DeletionOut:
    """Mark the account for deletion; its rows and files are removed within 24 hours."""
    now = context.now()
    record_event(
        db,
        AuditAction.ACCOUNT_DELETE,
        actor_id=principal.user.id,
        now=now,
        target_type="user",
        target_id=principal.user.id,
    )
    mark_for_deletion(db, principal.user.id, now)
    record_erasure(context.store, principal.user.provider, principal.user.subject, now)
    db.commit()
    context.cookies.clear_session(response)
    return schemas.DeletionOut(
        scheduled=True,
        message="Account deletion scheduled. Every row and file is removed within 24 hours.",
    )

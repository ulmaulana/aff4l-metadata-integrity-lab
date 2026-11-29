"""The account page: usage against quota, password change, export my data, delete
my account (PRD F1)."""

from fastapi import APIRouter, Request, Response

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError
from coverage_api.middleware import client_address
from coverage_api.security import AnyPrincipal, Context, CurrentPrincipal, DbSession
from coverage_api.throttle import count_password_attempt, give_back, too_many_attempts
from coverage_api.views import usage_out, user_out
from coverage_db.accounts import (
    create_session,
    export_account,
    lock_user,
    mark_for_deletion,
    revoke_user_sessions,
    set_password,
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
    "downloaded separately; the password hash, stored paths and token hashes are "
    "internal and left out."
)


@router.get("", operation_id="getAccount", response_model=schemas.AccountOut)
def get_account(principal: CurrentPrincipal, db: DbSession, context: Context) -> schemas.AccountOut:
    return schemas.AccountOut(
        user=user_out(principal.user),
        usage=usage_out(usage(db, principal.user.id, context.now()), context.quotas),
    )


@router.post("/password", operation_id="changePassword", response_model=schemas.PasswordChangeOut)
def change_password(
    body: schemas.PasswordChangeIn,
    request: Request,
    response: Response,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
) -> schemas.PasswordChangeOut:
    """Set a new password. Every other session of the account ends and this one is
    replaced by a new session.

    422 codes: `current_password_invalid`, `password_too_short`, `password_too_long`,
    `password_matches_username`. 429 `too_many_attempts` with Retry-After (failed
    attempts count with the sign-in failures of the account and the address).
    """
    user = principal.user
    password = new_password(body.new_password.get_secret_value(), user.username)
    now = context.now()
    counted = count_password_attempt(
        db,
        context.rate_limit_key,
        username=user.username,
        address=client_address(request.scope, context.settings.trusted_ip_header),
        now=now,
        limits=context.auth_limits,
    )
    db.commit()
    if not counted.allowed:
        raise too_many_attempts(counted, "Changing the password")
    current = sign_in_password(body.current_password.get_secret_value())
    verified = user.password_hash
    valid = check_password(current, verified)
    if valid:
        # A reset or another change that committed during the check wins (it ended
        # this session too); lock_user reloads the row under the lock.
        locked = lock_user(db, user.id)
        valid = (
            locked is not None and locked.deleted_at is None and locked.password_hash == verified
        )
    if not valid:
        db.rollback()
        raise ApiError(
            422,
            "current_password_invalid",
            "Changing the password failed: the current password is wrong.",
        )
    give_back(db, counted)
    set_password(db, user.id, hash_password(password), now)
    ended = revoke_user_sessions(db, user.id)
    issued = create_session(db, user.id, now)
    record_event(
        db,
        AuditAction.PASSWORD_CHANGE,
        actor_id=user.id,
        now=now,
        target_type="user",
        target_id=user.id,
        details={"sessions": ended},
    )
    db.commit()
    context.cookies.set_session(response, issued.token, issued.csrf_token)
    return schemas.PasswordChangeOut(changed=True, other_sessions_ended=max(0, ended - 1))


@router.get("/export", operation_id="exportAccountData", response_model=schemas.AccountExportOut)
def export_account_data(
    response: Response, principal: AnyPrincipal, db: DbSession, context: Context
) -> schemas.AccountExportOut:
    """Every row stored for the account; also open to suspended accounts (PRD F1)."""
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


@router.delete("", operation_id="deleteAccount", response_model=schemas.DeletionOut)
def delete_account(
    response: Response, principal: AnyPrincipal, db: DbSession, context: Context
) -> schemas.DeletionOut:
    """Mark the account for deletion; its rows and files are removed within 24 hours.

    Also open to suspended accounts (PRD F1).
    """
    now = context.now()
    user = principal.user
    record_event(
        db,
        AuditAction.ACCOUNT_DELETE,
        actor_id=user.id,
        now=now,
        target_type="user",
        target_id=user.id,
    )
    mark_for_deletion(db, user.id, now)
    # The ledger entry outlives a database restore (coverage_db.erasure); it is
    # written before the commit, so a recorded deletion always has one.
    record_erasure(context.store, context.ledger_key, user.id, user.created_at, now)
    db.commit()
    context.cookies.clear_session(response)
    return schemas.DeletionOut(
        scheduled=True,
        message="Account deletion scheduled. Every row and file is removed within 24 hours.",
    )

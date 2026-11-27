"""The account page: usage against quota, export my data, delete my account (PRD F1)."""

from fastapi import APIRouter, Response

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.views import usage_out, user_out
from coverage_db.accounts import export_account, mark_for_deletion
from coverage_db.audit import record_event
from coverage_db.enums import AuditAction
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
    db.commit()
    context.cookies.clear_session(response)
    return schemas.DeletionOut(
        scheduled=True,
        message="Account deletion scheduled. Every row and file is removed within 24 hours.",
    )

"""Admin (F12): queue health, verifier adapters, accounts with quota use, audit log.

The admin role is an account's `is_admin` flag, set only with
`python -m coverage_api.manage set-admin`. Admin accounts cannot be suspended
or deleted through the API; revoke the role with the command first.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError, not_found
from coverage_api.security import AdminPrincipal, Context, DbSession
from coverage_api.views import audit_event_out, queue_status_out, usage_out, user_out
from coverage_core.capability import bundled_tables
from coverage_core.errors import OpenSSLUnavailable
from coverage_core.openssl import openssl_version
from coverage_db.accounts import get_user, mark_for_deletion, set_suspended, usernames_by_id
from coverage_db.admin import list_accounts, queue_status
from coverage_db.audit import list_events, record_event
from coverage_db.enums import AuditAction
from coverage_db.erasure import record_erasure
from coverage_db.models import User
from coverage_db.runs import runs_in_service

router = APIRouter(prefix="/api/admin", tags=["admin"], responses=COMMON_RESPONSES)


def _managed_user(db: DbSession, user_id: int) -> User:
    user = get_user(db, user_id)
    if user is None or user.is_system or user.deleted_at is not None:
        raise not_found("Account")
    if user.is_admin:
        raise ApiError(
            409,
            "admin_account",
            "Admin accounts are not changed here: revoke the role with "
            "`manage set-admin --revoke` first.",
        )
    return user


@router.get("/queue", operation_id="getQueueStatus", response_model=schemas.QueueStatusOut)
def get_queue_status(principal: AdminPrincipal, db: DbSession) -> schemas.QueueStatusOut:
    return queue_status_out(queue_status(db))


@router.get(
    "/verifiers", operation_id="getVerifierHealth", response_model=schemas.VerifierHealthOut
)
def get_verifier_health(principal: AdminPrincipal, context: Context) -> schemas.VerifierHealthOut:
    adapters = context.adapters()
    health = []
    for adapter in adapters.values():
        state = adapter.health()
        table = adapter.capabilities
        health.append(
            schemas.AdapterHealthOut(
                key=adapter.key,
                display_name=adapter.display_name,
                version=adapter.version,
                mode=adapter.mode,
                runs_in_service=runs_in_service(adapter.key, adapter.mode),
                healthy=state.ok,
                detail=state.detail,
                capability_confirmed=table.confirmed,
                capability_source=table.source,
                protections={p.value: s for p, s in table.protections.items()},
            )
        )
    adapter_versions = {(a.key, a.version) for a in adapters.values()}
    tables = [
        schemas.CapabilityTableOut(
            verifier=table.verifier,
            display_name=table.display_name,
            version=table.version,
            mode=table.mode,
            confirmed=table.confirmed,
            source=table.source,
            has_adapter=key in adapter_versions,
            protections={p.value: s for p, s in table.protections.items()},
        )
        for key, table in bundled_tables().items()
    ]
    return schemas.VerifierHealthOut(
        openssl=openssl_health(), adapters=health, capability_tables=tables
    )


def openssl_health() -> schemas.OpenSSLHealthOut:
    """Whether `openssl version` runs here (PRD section 12: is it on Vercel?)."""
    try:
        version = openssl_version()
    except OpenSSLUnavailable as error:
        return schemas.OpenSSLHealthOut(available=False, version=None, detail=str(error))
    return schemas.OpenSSLHealthOut(
        available=True, version=version, detail="openssl version succeeded"
    )


@router.get("/users", operation_id="listUsers", response_model=schemas.AdminUserPage)
def list_users(
    principal: AdminPrincipal,
    db: DbSession,
    context: Context,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.AdminUserPage:
    page = list_accounts(db, context.now(), limit=limit, offset=offset)
    return schemas.AdminUserPage(
        items=[
            schemas.AdminUserOut(
                user=user_out(item.user),
                usage=usage_out(item.usage, context.quotas),
                deletion_pending=item.user.deleted_at is not None,
                password_set=item.user.password_hash is not None,
            )
            for item in page.items
        ],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def _set_suspension(
    user_id: int, suspended: bool, principal: AdminPrincipal, db: DbSession, context: Context
) -> schemas.UserOut:
    user = _managed_user(db, user_id)
    now = context.now()
    set_suspended(db, user.id, suspended, now)
    record_event(
        db,
        AuditAction.ADMIN_SUSPEND if suspended else AuditAction.ADMIN_UNSUSPEND,
        actor_id=principal.user.id,
        now=now,
        target_type="user",
        target_id=user.id,
    )
    db.commit()
    db.refresh(user)
    return user_out(user)


@router.post("/users/{user_id}/suspend", operation_id="suspendUser", response_model=schemas.UserOut)
def suspend_user(
    user_id: int, principal: AdminPrincipal, db: DbSession, context: Context
) -> schemas.UserOut:
    """Block an account: it can no longer use the API, and its share links stop working."""
    return _set_suspension(user_id, True, principal, db, context)


@router.post(
    "/users/{user_id}/unsuspend", operation_id="unsuspendUser", response_model=schemas.UserOut
)
def unsuspend_user(
    user_id: int, principal: AdminPrincipal, db: DbSession, context: Context
) -> schemas.UserOut:
    return _set_suspension(user_id, False, principal, db, context)


@router.delete(
    "/users/{user_id}", operation_id="deleteUserData", response_model=schemas.DeletionOut
)
def delete_user_data(
    user_id: int, principal: AdminPrincipal, db: DbSession, context: Context
) -> schemas.DeletionOut:
    """Mark an account for deletion; maintenance removes its rows and files within 24 hours."""
    user = _managed_user(db, user_id)
    now = context.now()
    mark_for_deletion(db, user.id, now)
    record_erasure(context.store, context.ledger_key, user.id, user.created_at, now)
    record_event(
        db,
        AuditAction.ADMIN_DELETE,
        actor_id=principal.user.id,
        now=now,
        target_type="user",
        target_id=user.id,
    )
    db.commit()
    return schemas.DeletionOut(
        scheduled=True,
        message="Account deletion scheduled. Every row and file is removed within 24 hours.",
    )


@router.get("/audit", operation_id="listAuditEvents", response_model=schemas.AuditPage)
def list_audit_events(
    principal: AdminPrincipal,
    db: DbSession,
    action: AuditAction | None = None,
    actor_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.AuditPage:
    page = list_events(db, limit=limit, offset=offset, action=action, actor_id=actor_id)
    usernames = usernames_by_id(db, [e.actor_id for e in page.items if e.actor_id is not None])
    return schemas.AuditPage(
        items=[audit_event_out(event, usernames) for event in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )

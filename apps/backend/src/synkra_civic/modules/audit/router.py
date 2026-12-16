"""Audit inspection endpoint (auditor role, tenant-scoped, read-only)."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from synkra_civic.modules.audit import service as audit_service
from synkra_civic.modules.audit.models import AuditLog
from synkra_civic.modules.tenancy.context import TenantContext, tenant_context
from synkra_civic.shared.rbac import Action

router = APIRouter(prefix="/api/v1/admin", tags=["audit"])

audit_read_ctx = tenant_context(Action.AUDIT_READ, "tenant")


class AuditEntryRead(BaseModel):
    id: int
    tenant_id: uuid.UUID | None
    actor_type: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: str | None
    metadata: dict
    ip: str | None
    user_agent: str | None
    created_at: dt.datetime


@router.get("/audit", dependencies=[Depends(audit_read_ctx)])
async def list_audit(
    ctx: TenantContext = Depends(audit_read_ctx),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    """Paginated, newest-first. RLS scopes every row to the caller's
    tenant; platform events (tenant_id NULL) are not visible here."""
    from sqlalchemy import func as sa_func
    from sqlalchemy import select

    base = select(AuditLog)
    items_result = await ctx.session.execute(
        base.order_by(AuditLog.id.desc()).limit(limit).offset(offset)
    )
    total_result = await ctx.session.execute(
        select(sa_func.count()).select_from(AuditLog)
    )

    # Reading the audit trail is itself audited (caller, tenant, filters).
    await audit_service.record(
        ctx.session,
        actor_type="user",
        actor_id=str(ctx.principal.user.id),
        action="audit.read",
        resource_type="audit_log",
        tenant_id=ctx.tenant.id,
        metadata={"limit": limit, "offset": offset},
    )
    await ctx.session.commit()

    return {
        "items": [
            AuditEntryRead(
                id=row.id,
                tenant_id=row.tenant_id,
                actor_type=row.actor_type,
                actor_id=row.actor_id,
                action=row.action,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                metadata=row.meta,
                ip=row.ip,
                user_agent=row.user_agent,
                created_at=row.created_at,
            ).model_dump(mode="json")
            for row in items_result.scalars()
        ],
        "limit": limit,
        "offset": offset,
        "total": total_result.scalar_one(),
    }

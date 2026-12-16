"""Platform administration (Synkra staff) — Stage 1 close-out.

Platform role model (interim, documented in docs/architecture):
platform staff authenticate through the same realm; their authority comes
from the token's realm roles (e.g. ``synkra_super_admin``) because platform
actors are not members of any tenant. Tenant-scoped roles remain in the
database. Tenant data is never read through this module's request path —
provisioning writes run on a separate platform database connection.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.audit import service as audit_service
from synkra_civic.shared.db import Database, request_session
from synkra_civic.shared.security import Principal, get_principal

PLATFORM_ROLE = "synkra_super_admin"

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])


class TenantProvisionRequest(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=64)
    name: str = Field(min_length=1, max_length=128)
    admin_keycloak_subject: str = Field(min_length=1, max_length=128)
    admin_email: str | None = Field(default=None, max_length=254)
    admin_display_name: str | None = Field(default=None, max_length=128)


class TenantProvisionResponse(BaseModel):
    tenant_id: uuid.UUID
    slug: str
    config_version: int
    admin_membership: bool


def _is_platform_admin(principal: Principal) -> bool:
    realm_roles = (principal.claims.get("realm_access") or {}).get("roles") or []
    if PLATFORM_ROLE in realm_roles:
        return True
    return any(a.role == PLATFORM_ROLE for a in principal.role_assignments)


async def _platform_database(request: Request) -> Database:
    """Separate connection for platform writes (tenant table is read-only
    for the tenant app role; see migration 0002)."""
    database: Database | None = getattr(request.app.state, "platform_database", None)
    if database is None:
        raise HTTPException(status_code=503, detail="Platform database unavailable")
    return database


@router.post("/tenants", status_code=201, dependencies=[Depends(get_principal)])
async def provision_tenant(
    body: TenantProvisionRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(request_session),
) -> dict:
    """Create a tenant, seed config v1 and the first municipal admin."""
    if not _is_platform_admin(principal):
        raise HTTPException(status_code=403, detail="Platform admin required")

    platform = await _platform_database(request)
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    async with platform.session_factory() as p:
        exists = (
            await p.execute(text("SELECT 1 FROM tenant WHERE slug = :slug"), {"slug": body.slug})
        ).scalar_one_or_none()
        if exists:
            raise HTTPException(status_code=409, detail="Tenant slug already exists")

        tenant_id = (
            await p.execute(
                text(
                    "INSERT INTO tenant (slug, name, status) "
                    "VALUES (:slug, :name, 'active') RETURNING id"
                ),
                {"slug": body.slug, "name": body.name},
            )
        ).scalar_one()

        await p.execute(
            text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(tenant_id)}
        )

        await p.execute(
            text(
                "INSERT INTO municipality_config (tenant_id, version, config) "
                "VALUES (:tenant_id, 1, CAST(:config AS jsonb))"
            ),
            {"tenant_id": tenant_id, "config": '{"services": [], "sla_days": 10}'},
        )

        user_result = await p.execute(
            text('SELECT id FROM "user" WHERE keycloak_subject = :subject'),
            {"subject": body.admin_keycloak_subject},
        )
        admin_id = user_result.scalar_one_or_none()
        if admin_id is None:
            admin_id = (
                await p.execute(
                    text(
                        'INSERT INTO "user" (keycloak_subject, user_type, email, display_name) '
                        "VALUES (:subject, 'staff', :email, :name) RETURNING id"
                    ),
                    {
                        "subject": body.admin_keycloak_subject,
                        "email": body.admin_email,
                        "name": body.admin_display_name,
                    },
                )
            ).scalar_one()

        await p.execute(
            text(
                "INSERT INTO tenant_membership (user_id, tenant_id, status) "
                "VALUES (:user_id, :tenant_id, 'active') ON CONFLICT DO NOTHING"
            ),
            {"user_id": admin_id, "tenant_id": tenant_id},
        )
        await p.execute(
            text(
                "INSERT INTO role_assignment (tenant_id, user_id, role, scope_type) "
                "VALUES (:tenant_id, :user_id, 'municipal_admin', 'tenant') "
                "ON CONFLICT DO NOTHING"
            ),
            {"tenant_id": tenant_id, "user_id": admin_id},
        )
        await p.commit()

    # Audits: platform chain for the provisioning, tenant chains for config
    # and the admin membership (best-effort on the request session).
    await audit_service.record(
        session,
        actor_type="user",
        actor_id=str(principal.user.id),
        action="tenant.provisioned",
        resource_type="tenant",
        resource_id=str(tenant_id),
        tenant_id=None,
        metadata={"slug": body.slug, "name": body.name},
        ip=ip,
        user_agent=user_agent,
    )
    await session.commit()

    return {
        "tenant_id": str(tenant_id),
        "slug": body.slug,
        "config_version": 1,
        "admin_membership": True,
    }

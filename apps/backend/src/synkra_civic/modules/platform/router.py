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
    """Create tenant + config v1 + first municipal admin, ATOMICALLY.

    Every write — including all audit events (platform event and the new
    tenant's own chain entries) — happens in ONE transaction on the
    platform connection: a failure leaves no tenant and no audit row.
    """
    if not _is_platform_admin(principal):
        raise HTTPException(status_code=403, detail="Platform admin required")

    platform: Database | None = getattr(request.app.state, "platform_database", None)
    if platform is None:  # fail closed (defence in depth; router is unmounted anyway)
        raise HTTPException(status_code=503, detail="Platform database not configured")
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    async with platform.session_factory() as p:
        exists = (
            await p.execute(text("SELECT 1 FROM tenant WHERE slug = :slug"), {"slug": body.slug})
        ).scalar_one_or_none()
        if exists:
            raise HTTPException(status_code=409, detail="Tenant slug already exists")

        try:
            # Platform scope: RLS permits platform-chain audit rows only with
            # this transaction context (tenant sessions can never set it).
            await p.execute(
                text("SELECT set_config('app.actor_scope', 'platform', true)")
            )
            tenant_id = (
                await p.execute(
                    text(
                        "INSERT INTO tenant (slug, name, status) "
                        "VALUES (:slug, :name, 'active') RETURNING id"
                    ),
                    {"slug": body.slug, "name": body.name},
                )
            ).scalar_one()

            # Tenant context for the new tenant's own chain events.
            await p.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(tenant_id)},
            )

            config_id = (
                await p.execute(
                    text(
                        "INSERT INTO municipality_config (tenant_id, version, config) "
                        "VALUES (:tenant_id, 1, CAST(:config AS jsonb)) RETURNING id"
                    ),
                    {"tenant_id": tenant_id, "config": '{"services": [], "sla_days": 10}'},
                )
            ).scalar_one()
            await audit_service.record(
                p,
                actor_type="user",
                actor_id=str(principal.user.id),
                action="config.created",
                resource_type="municipality_config",
                resource_id=str(config_id),
                tenant_id=tenant_id,
                metadata={"version": 1},
                ip=ip,
                user_agent=user_agent,
            )

            admin_id = (
                await p.execute(
                    text('SELECT id FROM "user" WHERE keycloak_subject = :subject'),
                    {"subject": body.admin_keycloak_subject},
                )
            ).scalar_one_or_none()
            if admin_id is None:
                # The subject may not have logged in yet — the row links on
                # first login (keycloak_subject is the join key). Intentional
                # onboarding behaviour; see ADR-004.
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
                    "VALUES (:user_id, :tenant_id, 'active') "
                    "ON CONFLICT (user_id, tenant_id) DO NOTHING"
                ),
                {"user_id": admin_id, "tenant_id": tenant_id},
            )
            membership_id = (
                await p.execute(
                    text(
                        "SELECT id FROM tenant_membership "
                        "WHERE user_id = :user_id AND tenant_id = :tenant_id"
                    ),
                    {"user_id": admin_id, "tenant_id": tenant_id},
                )
            ).scalar_one()
            await audit_service.record(
                p,
                actor_type="user",
                actor_id=str(principal.user.id),
                action="membership.created",
                resource_type="tenant_membership",
                resource_id=str(membership_id),
                tenant_id=tenant_id,
                metadata={"user_id": str(admin_id)},
                ip=ip,
                user_agent=user_agent,
            )

            # No unique constraint on role_assignment: a plain INSERT (no
            # ON CONFLICT) so a genuine duplicate is a loud error, never a
            # silent no-op. Existence is asserted below before commit.
            role_assignment_id = (
                await p.execute(
                    text(
                        "INSERT INTO role_assignment (tenant_id, user_id, role, scope_type) "
                        "VALUES (:tenant_id, :user_id, 'municipal_admin', 'tenant')"
                        "RETURNING id"
                    ),
                    {"tenant_id": tenant_id, "user_id": admin_id},
                )
            ).scalar_one()
            await audit_service.record(
                p,
                actor_type="user",
                actor_id=str(principal.user.id),
                action="role_assignment.created",
                resource_type="role_assignment",
                resource_id=str(role_assignment_id),
                tenant_id=tenant_id,
                metadata={"user_id": str(admin_id), "role": "municipal_admin"},
                ip=ip,
                user_agent=user_agent,
            )
            await audit_service.record(
                p,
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

            # Assert the first admin actually has the role before commit.
            role_exists = (
                await p.execute(
                    text(
                        "SELECT 1 FROM role_assignment WHERE id = :id AND role = 'municipal_admin'"
                    ),
                    {"id": role_assignment_id},
                )
            ).scalar_one_or_none()
            if role_exists is None:
                raise RuntimeError("first-admin role assignment missing after insert")

            await p.commit()
        except Exception:
            await p.rollback()
            raise

    return {
        "tenant_id": str(tenant_id),
        "slug": body.slug,
        "config_version": 1,
        "admin_membership": True,
    }

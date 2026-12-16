"""Tenant resolution and tenant-scoped reference data services.

Every function here operates on a session that MUST carry tenant context
(`app.tenant_id`) when it touches tenant-owned tables — enforced by RLS at
the database and by `require_tenant_id` raising `TenantContextError`
before any query runs.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.tenancy.models import Department, Tenant
from synkra_civic.shared.db import require_tenant_id


async def resolve_active_tenant_by_slug(session: AsyncSession, slug: str) -> Tenant | None:
    """Platform-level lookup (tenant table has no RLS): None when unknown."""
    result = await session.execute(select(Tenant).where(Tenant.slug == slug))
    tenant = result.scalar_one_or_none()
    if tenant is None or tenant.status != "active":
        return None
    return tenant


async def list_departments(session: AsyncSession) -> list[Department]:
    tenant_id = await require_tenant_id(session)
    result = await session.execute(
        select(Department).where(Department.tenant_id == tenant_id).order_by(Department.name)
    )
    return list(result.scalars())


async def get_department(session: AsyncSession, department_id: uuid.UUID) -> Department | None:
    """Returns None for other tenants' rows — RLS hides them (=> HTTP 404)."""
    tenant_id = await require_tenant_id(session)
    result = await session.execute(
        select(Department).where(
            Department.id == department_id, Department.tenant_id == tenant_id
        )
    )
    return result.scalar_one_or_none()


async def create_department(
    session: AsyncSession, *, slug: str, name: str, email: str | None
) -> Department:
    tenant_id = await require_tenant_id(session)
    department = Department(tenant_id=tenant_id, slug=slug, name=name, email=email, active=True)
    session.add(department)
    await session.flush()
    return department

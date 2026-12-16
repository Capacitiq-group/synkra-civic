"""Tenant context resolution for the request path.

INTERIM (PR-003): the tenant is selected with the `X-Tenant-Slug` header
and validated against the database (must exist and be active). This only
SELECTS which tenant a request talks to — there is no authentication yet,
so no route leaks data between tenants thanks to RLS.

PR-004 replaces the header with resolution from the authenticated
principal's tenant memberships in our own database; the rest of this
module (and the RLS contract) stays unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.tenancy.models import Tenant
from synkra_civic.modules.tenancy.service import resolve_active_tenant_by_slug
from synkra_civic.shared.db import request_session, set_tenant

TENANT_HEADER = "X-Tenant-Slug"


@dataclass(frozen=True)
class TenantContext:
    tenant: Tenant
    session: AsyncSession


async def get_tenant_context(
    request: Request,
    session: AsyncSession = Depends(request_session),
) -> TenantContext:
    """Resolve + validate the tenant for this request and bind RLS context."""
    slug = request.headers.get(TENANT_HEADER)
    if not slug:
        raise HTTPException(status_code=403, detail="Tenant context required")

    tenant = await resolve_active_tenant_by_slug(session, slug)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Unknown tenant")

    await set_tenant(session, tenant.id)
    return TenantContext(tenant=tenant, session=session)

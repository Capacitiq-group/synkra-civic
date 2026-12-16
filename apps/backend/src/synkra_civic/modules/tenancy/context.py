"""Tenant context resolution for the request path.

The tenant is resolved from the authenticated principal's tenant
memberships in OUR database — never from a header or token claim alone.
The `X-Tenant-Slug` header only *selects* among the caller's own
memberships; it grants nothing.

Actions are authorized after the tenant is resolved and the RLS context
is bound, so role assignments are evaluated against the correct tenant.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.tenancy.models import Tenant
from synkra_civic.shared.db import request_session, set_tenant
from synkra_civic.shared.policy import ForbiddenError, Resource, authorize
from synkra_civic.shared.security import Principal, get_principal

TENANT_HEADER = "X-Tenant-Slug"


@dataclass(frozen=True)
class TenantContext:
    tenant: Tenant
    session: AsyncSession
    principal: Principal


async def _tenant_row(session: AsyncSession, **filters: object) -> Tenant | None:
    result = await session.execute(select(Tenant).filter_by(**filters))
    return result.scalar_one_or_none()


async def _resolve_membership_tenant(
    request: Request, principal: Principal, session: AsyncSession
) -> Tenant:
    """Pick the tenant for this request from the principal's memberships."""
    memberships = principal.memberships
    if not memberships:
        raise HTTPException(status_code=403, detail="No tenant membership")

    active_tenant_ids = {m.tenant_id for m in memberships}
    slug = request.headers.get(TENANT_HEADER)

    if slug:
        tenant = await _tenant_row(session, slug=slug)
        if tenant is None:
            raise HTTPException(status_code=404, detail="Unknown tenant")
        if tenant.id not in active_tenant_ids:
            # 404 (not 403) so callers cannot enumerate tenant slugs.
            raise HTTPException(status_code=404, detail="Unknown tenant")
        return tenant

    if len(active_tenant_ids) == 1:
        membership = memberships[0]
        tenant = await _tenant_row(session, id=membership.tenant_id)
        if tenant is None:
            raise HTTPException(status_code=403, detail="Tenant unavailable")
        return tenant

    raise HTTPException(
        status_code=403, detail="Multiple tenants available — set X-Tenant-Slug"
    )


def tenant_context(action: str, resource_type: str = "tenant") -> Callable[..., Any]:
    """Dependency factory: resolve tenant from membership, bind RLS context,
    authorize `action`. The route additionally authorizes specific
    resources (e.g. one department) when it needs narrower scoping."""

    async def dependency(
        request: Request,
        principal: Principal = Depends(get_principal),
        session: AsyncSession = Depends(request_session),
    ) -> TenantContext:
        tenant = await _resolve_membership_tenant(request, principal, session)
        principal.tenant_id = tenant.id
        await set_tenant(session, tenant.id)
        try:
            authorize(principal, action, Resource(resource_type))
        except ForbiddenError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return TenantContext(tenant=tenant, session=session, principal=principal)

    dependency.__synkra_auth__ = True  # type: ignore[attr-defined]
    return dependency

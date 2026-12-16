"""Tenant-scoped admin endpoints (departments as the Stage-1a resource).

All of these resolve the tenant from the principal's memberships and
authorize the action through the policy module before touching data; RLS
is the second line of defence. The named context dependencies below are
declared both as route-level dependencies (the authorization-check
invariant test walks those) and as endpoint parameters — same callable,
so FastAPI resolves each once per request.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from synkra_civic.modules.tenancy.context import TenantContext, tenant_context
from synkra_civic.modules.tenancy.schemas import DepartmentCreate, DepartmentRead
from synkra_civic.modules.tenancy.service import (
    create_department,
    get_department,
    list_departments,
)
from synkra_civic.shared.policy import Resource, authorize
from synkra_civic.shared.rbac import Action

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

departments_read_ctx = tenant_context(Action.DEPARTMENT_READ, "department")
departments_write_ctx = tenant_context(Action.DEPARTMENT_WRITE, "department")


@router.get(
    "/departments",
    response_model=list[DepartmentRead],
    dependencies=[Depends(departments_read_ctx)],
)
async def read_departments(
    ctx: TenantContext = Depends(departments_read_ctx),
) -> list[DepartmentRead]:
    departments = await list_departments(ctx.session)
    return [DepartmentRead.model_validate(d) for d in departments]


@router.get(
    "/departments/{department_id}",
    response_model=DepartmentRead,
    dependencies=[Depends(departments_read_ctx)],
)
async def read_department(
    department_id: uuid.UUID,
    ctx: TenantContext = Depends(departments_read_ctx),
) -> DepartmentRead:
    # Department-scoped roles may only read their own department.
    authorize(ctx.principal, Action.DEPARTMENT_READ, Resource("department", department_id))
    # RLS makes other tenants' rows invisible -> service returns None -> 404.
    department = await get_department(ctx.session, department_id)
    if department is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")
    return DepartmentRead.model_validate(department)


@router.post(
    "/departments",
    response_model=DepartmentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(departments_write_ctx)],
)
async def add_department(
    body: DepartmentCreate,
    ctx: TenantContext = Depends(departments_write_ctx),
) -> DepartmentRead:
    department = await create_department(
        ctx.session, slug=body.slug, name=body.name, email=body.email
    )
    await ctx.session.commit()
    return DepartmentRead.model_validate(department)

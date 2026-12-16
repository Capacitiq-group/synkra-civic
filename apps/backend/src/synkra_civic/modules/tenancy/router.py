"""Tenant-scoped admin endpoints (departments as the Stage-1a resource)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from synkra_civic.modules.tenancy.context import TenantContext, get_tenant_context
from synkra_civic.modules.tenancy.schemas import DepartmentCreate, DepartmentRead
from synkra_civic.modules.tenancy.service import (
    create_department,
    get_department,
    list_departments,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/departments", response_model=list[DepartmentRead])
async def read_departments(
    ctx: TenantContext = Depends(get_tenant_context),
) -> list[DepartmentRead]:
    departments = await list_departments(ctx.session)
    return [DepartmentRead.model_validate(d) for d in departments]


@router.get("/departments/{department_id}", response_model=DepartmentRead)
async def read_department(
    department_id: uuid.UUID,
    ctx: TenantContext = Depends(get_tenant_context),
) -> DepartmentRead:
    # RLS makes other tenants' rows invisible -> service returns None -> 404.
    department = await get_department(ctx.session, department_id)
    if department is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")
    return DepartmentRead.model_validate(department)


@router.post("/departments", response_model=DepartmentRead, status_code=status.HTTP_201_CREATED)
async def add_department(
    body: DepartmentCreate,
    ctx: TenantContext = Depends(get_tenant_context),
) -> DepartmentRead:
    department = await create_department(
        ctx.session, slug=body.slug, name=body.name, email=body.email
    )
    await ctx.session.commit()
    return DepartmentRead.model_validate(department)

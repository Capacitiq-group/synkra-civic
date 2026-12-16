"""Identity endpoints."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from synkra_civic.shared.policy import authorize
from synkra_civic.shared.rbac import Action
from synkra_civic.shared.security import Principal, get_principal

router = APIRouter(prefix="/api/v1", tags=["identity"])


class MembershipRead(BaseModel):
    tenant_id: uuid.UUID
    status: str


class RoleAssignmentRead(BaseModel):
    tenant_id: uuid.UUID
    role: str
    scope_type: str
    scope_id: uuid.UUID | None
    read_only: bool
    expires_at: dt.datetime | None


class UserRead(BaseModel):
    id: uuid.UUID
    user_type: str
    email: str | None
    display_name: str | None
    status: str


class MeResponse(BaseModel):
    user: UserRead
    memberships: list[MembershipRead]
    role_assignments: list[RoleAssignmentRead]


@router.get("/me", response_model=MeResponse, dependencies=[Depends(get_principal)])
async def me(principal: Principal = Depends(get_principal)) -> MeResponse:
    # `me:read` is every authenticated principal's own resource.
    authorize(principal, Action.ME_READ)
    return MeResponse(
        user=UserRead(
            id=principal.user.id,
            user_type=principal.user.user_type,
            email=principal.user.email,
            display_name=principal.user.display_name,
            status=principal.user.status,
        ),
        memberships=[
            MembershipRead(tenant_id=m.tenant_id, status=m.status) for m in principal.memberships
        ],
        role_assignments=[
            RoleAssignmentRead(
                tenant_id=a.tenant_id,
                role=str(a.role),
                scope_type=a.scope_type,
                scope_id=a.scope_id,
                read_only=a.read_only,
                expires_at=a.expires_at,
            )
            for a in principal.role_assignments
        ],
    )

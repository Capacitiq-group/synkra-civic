"""Identity services: provisioning and principal loading.

The local `user` row is provisioned idempotently on the first authenticated
call after Keycloak authenticates the person (ADR-002). Residents are
realm-registered by Keycloak itself; staff accounts may be federated from
a municipality's own identity provider, configured per tenant at
onboarding.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.identity.models import RoleAssignment, TenantMembership, User

SYNKRA_ROLE_PREFIXES = ("synkra_",)


def derive_user_type(claims: dict) -> str:
    """resident/staff from the token's authorized party; synkra when the
    token carries a Synkra platform role."""
    realm_roles = (claims.get("realm_access") or {}).get("roles") or []
    if any(str(r).startswith(SYNKRA_ROLE_PREFIXES) for r in realm_roles):
        return "synkra"
    azp = claims.get("azp") or claims.get("client_id") or ""
    return "resident" if azp == "civic-resident" else "staff"


async def get_or_provision_user(session: AsyncSession, claims: dict) -> User:
    """Fetch the user row by Keycloak subject, creating it on first sight."""
    subject: str = claims["sub"]
    result = await session.execute(select(User).where(User.keycloak_subject == subject))
    user = result.scalar_one_or_none()
    if user is not None:
        return user

    user = User(
        keycloak_subject=subject,
        user_type=derive_user_type(claims),
        email=claims.get("email"),
        display_name=claims.get("name") or claims.get("preferred_username"),
        status="active",
    )
    session.add(user)
    await session.flush()

    from synkra_civic.modules.audit import service as audit_service

    await audit_service.record(
        session,
        actor_type="system",
        actor_id=subject,
        action="identity.user_provisioned",
        resource_type="user",
        resource_id=str(user.id),
        tenant_id=None,
        metadata={"user_type": user.user_type, "email": user.email},
    )
    await session.commit()  # provisioning is its own idempotent unit
    return user


async def list_memberships(session: AsyncSession, user_id: uuid.UUID) -> list[TenantMembership]:
    result = await session.execute(
        select(TenantMembership).where(
            TenantMembership.user_id == user_id, TenantMembership.status == "active"
        )
    )
    return list(result.scalars())


async def list_role_assignments(
    session: AsyncSession, user_id: uuid.UUID
) -> list[RoleAssignment]:
    result = await session.execute(
        select(RoleAssignment).where(RoleAssignment.user_id == user_id)
    )
    return list(result.scalars())


async def assign_membership(
    session: AsyncSession,
    *,
    user: User,
    tenant_id: uuid.UUID,
    status: str = "active",
    actor: User | None = None,
) -> TenantMembership:
    """Grant (or reactivate) membership; audited as a membership change."""
    result = await session.execute(
        select(TenantMembership).where(
            TenantMembership.user_id == user.id, TenantMembership.tenant_id == tenant_id
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        membership = TenantMembership(user_id=user.id, tenant_id=tenant_id, status=status)
        session.add(membership)
        await session.flush()
    else:
        membership.status = status

    from synkra_civic.modules.audit import service as audit_service

    await audit_service.record(
        session,
        actor_type="user" if actor else "system",
        actor_id=str(actor.id) if actor else "system",
        action="identity.membership_changed",
        resource_type="tenant_membership",
        resource_id=str(membership.id),
        tenant_id=tenant_id,
        metadata={"user_id": str(user.id), "status": membership.status},
    )
    return membership


async def assign_role(
    session: AsyncSession,
    *,
    user: User,
    tenant_id: uuid.UUID,
    role: str,
    scope_type: str = "tenant",
    scope_id: uuid.UUID | None = None,
    read_only: bool = False,
    expires_at: dt.datetime | None = None,
    actor: User | None = None,
) -> RoleAssignment:
    """Create a role assignment; audited as a role/permission change."""
    assignment = RoleAssignment(
        tenant_id=tenant_id,
        user_id=user.id,
        role=str(role),
        scope_type=scope_type,
        scope_id=scope_id,
        read_only=read_only,
        expires_at=expires_at,
    )
    session.add(assignment)
    await session.flush()

    from synkra_civic.modules.audit import service as audit_service

    await audit_service.record(
        session,
        actor_type="user" if actor else "system",
        actor_id=str(actor.id) if actor else "system",
        action="identity.role_assigned",
        resource_type="role_assignment",
        resource_id=str(assignment.id),
        tenant_id=tenant_id,
        metadata={
            "user_id": str(user.id),
            "role": str(role),
            "scope_type": scope_type,
            "scope_id": str(scope_id) if scope_id else None,
            "read_only": read_only,
        },
    )
    return assignment

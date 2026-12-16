"""Identity services: provisioning and principal loading.

The local `user` row is provisioned idempotently on the first authenticated
call after Keycloak authenticates the person (ADR-002). Residents are
realm-registered by Keycloak itself; staff accounts may be federated from
a municipality's own identity provider, configured per tenant at
onboarding.
"""

from __future__ import annotations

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

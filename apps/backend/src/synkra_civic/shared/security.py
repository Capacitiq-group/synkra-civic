"""Authentication: Keycloak JWT validation and principal loading.

- Tokens are validated against the realm's JWKS (RS256), with audience
  checking against this deployment's client (`KEYCLOAK_CLIENT_ID`).
- The Keycloak `sub` claim is the immutable external identity; everything
  else the application needs (memberships, role assignments) is loaded
  from our own database, where it is tenant-isolated and auditable.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.identity.models import RoleAssignment, TenantMembership, User
from synkra_civic.modules.identity.service import (
    get_or_provision_user,
    list_memberships,
    list_role_assignments,
)
from synkra_civic.shared.config import Settings
from synkra_civic.shared.db import request_session

ALGORITHMS = ["RS256"]


@dataclass
class Principal:
    """The authenticated actor for one request."""

    user: User
    claims: dict
    memberships: list[TenantMembership] = field(default_factory=list)
    role_assignments: list[RoleAssignment] = field(default_factory=list)
    tenant_id: uuid.UUID | None = None  # set by tenant-context resolution


_jwk_client: jwt.PyJWKClient | None = None


def get_jwks_client(settings: Settings) -> jwt.PyJWKClient:
    """Cached JWKS client for the realm (Keycloak publishes its keys there)."""
    global _jwk_client
    if _jwk_client is None:
        url = (
            f"{settings.keycloak_url.rstrip('/')}/realms/{settings.keycloak_realm}"
            "/protocol/openid-connect/certs"
        )
        _jwk_client = jwt.PyJWKClient(url)
    return _jwk_client


def reset_jwks_client() -> None:
    """Test helper / config change hook: forget the cached JWKS client."""
    global _jwk_client
    _jwk_client = None


def decode_token(settings: Settings, token: str) -> dict:
    try:
        signing_key = get_jwks_client(settings).get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=ALGORITHMS,
            audience=settings.keycloak_client_id,
            options={"require": ["exp", "sub", "iss"]},
            issuer=f"{settings.keycloak_url.rstrip('/')}/realms/{settings.keycloak_realm}",
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc


async def load_principal(session: AsyncSession, claims: dict) -> Principal:
    user = await get_or_provision_user(session, claims)
    memberships = await list_memberships(session, user.id)
    assignments = await list_role_assignments(session, user.id)
    return Principal(
        user=user,
        claims=claims,
        memberships=memberships,
        role_assignments=assignments,
    )


async def get_principal(
    request: Request,
    session: AsyncSession = Depends(request_session),
) -> Principal:
    """FastAPI dependency: validate the Bearer token and load the principal."""
    auth = request.headers.get("Authorization")
    if not auth or not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization required")
    token = auth.removeprefix("Bearer ").strip()
    claims = decode_token(request.app.state.settings, token)
    principal = await load_principal(session, claims)
    return principal


# Marker used by the "every protected route has an authorization check" test.
get_principal.__synkra_auth__ = True  # type: ignore[attr-defined]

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
from synkra_civic.shared.db import Database, request_session
from synkra_civic.shared.logging import get_logger

ALGORITHMS = ["RS256"]

logger = get_logger(__name__)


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
    """Validate signature, issuer, and the audience/azp allowlists.

    The backend serves resident, staff and admin clients, so `aud` may be
    any of the configured KEYCLOAK_AUDIENCES and `azp` must be one of them
    (the realm export adds an audience mapper per client so access tokens
    carry their client ID in `aud` — see ADR-002).
    """
    audiences = settings.accepted_audiences
    try:
        signing_key = get_jwks_client(settings).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=ALGORITHMS,
            audience=list(audiences),
            options={"require": ["exp", "sub", "iss"]},
            issuer=f"{settings.keycloak_url.rstrip('/')}/realms/{settings.keycloak_realm}",
        )
        azp = claims.get("azp") or claims.get("client_id")
        if azp not in audiences:
            raise jwt.InvalidTokenError(f"azp {azp!r} is not an accepted client")
        return claims
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc


async def load_principal(
    request: Request, session: AsyncSession, claims: dict
) -> tuple[Principal, bool]:
    """Load (and provision on first sight) the principal.

    Returns (principal, created). The provisioning audit event is a
    PLATFORM-chain row: it is written through the platform connection (the
    tenant app role can never write platform rows) or, if none is
    configured, as a structured log record.
    """
    user, created = await get_or_provision_user(session, claims)
    memberships = await list_memberships(session, user.id)
    assignments = await list_role_assignments(session, user.id)
    principal = Principal(
        user=user,
        claims=claims,
        memberships=memberships,
        role_assignments=assignments,
    )
    if created:
        platform_db: Database | None = getattr(request.app.state, "platform_database", None)
        ip = request.client.host if request.client else None
        if platform_db is not None:
            from synkra_civic.modules.audit import service as audit_service

            async with platform_db.session_factory() as p:
                await audit_service.record(
                    p,
                    actor_type="system",
                    actor_id=user.keycloak_subject,
                    action="identity.user_provisioned",
                    resource_type="user",
                    resource_id=str(user.id),
                    tenant_id=None,
                    metadata={"user_type": user.user_type, "email": user.email},
                    ip=ip,
                    user_agent=request.headers.get("user-agent"),
                )
                await p.commit()
        else:
            logger.info(
                "identity.user_provisioned",
                user_id=str(user.id),
                user_type=user.user_type,
            )
    return principal, created


async def get_principal(
    request: Request,
    session: AsyncSession = Depends(request_session),
) -> Principal:
    """FastAPI dependency: validate the Bearer token and load the principal.

    Login success/failure are audited here (platform-level events with
    tenant_id NULL — the tenant is not resolved yet at this point).
    """
    auth = request.headers.get("Authorization")
    if not auth or not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization required")
    token = auth.removeprefix("Bearer ").strip()
    audit_kwargs = {
        "ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }

    try:
        claims = decode_token(request.app.state.settings, token)
    except HTTPException as exc:
        # Unauthenticated failures never write audit rows (a tenant session
        # cannot write platform rows, and the platform chain must not be a
        # cheap DoS target) — structured security log instead.
        logger.warning(
            "auth.login_failure",
            reason=str(exc.detail),
            ip=audit_kwargs["ip"],
            user_agent=audit_kwargs["user_agent"],
            request_id=getattr(request.state, "request_id", None),
        )
        raise

    principal, _created = await load_principal(request, session, claims)
    await session.commit()  # persist first-call provisioning
    logger.info(
        "auth.login_success",
        user_id=str(principal.user.id),
        azp=claims.get("azp"),
        ip=audit_kwargs["ip"],
    )
    return principal


# Marker used by the "every protected route has an authorization check" test.
get_principal.__synkra_auth__ = True  # type: ignore[attr-defined]

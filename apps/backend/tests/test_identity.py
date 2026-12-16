"""Identity tests: JWT validation, provisioning, /me, and the
"every protected route has an authorization check" invariant."""

from __future__ import annotations

import datetime as dt
import uuid

import jwt
from fastapi.routing import APIRoute

from synkra_civic.modules.identity.models import TenantMembership, User
from synkra_civic.shared.rbac import Role


async def test_me_provisions_user_on_first_call(app_client, token_factory) -> None:
    sub = f"resident-{uuid.uuid4().hex[:8]}"
    token = token_factory(sub=sub, azp="civic-resident", email="r@example.org", name="Resident")
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["email"] == "r@example.org"
    assert body["user"]["user_type"] == "resident"
    assert body["memberships"] == []
    assert body["role_assignments"] == []

    # Idempotent: same token -> same row, no duplicates.
    again = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert again.status_code == 200
    assert again.json()["user"]["id"] == body["user"]["id"]


async def test_me_requires_authorization(app_client) -> None:
    response = await app_client.get("/api/v1/me")
    assert response.status_code == 401


async def test_me_rejects_garbage_token(app_client) -> None:
    response = await app_client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-token"})
    assert response.status_code == 401


async def test_me_rejects_expired_token(app_client, token_factory) -> None:
    token = token_factory(sub=f"expired-{uuid.uuid4().hex[:6]}", expires_in=-10)
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert "expired" in response.json()["detail"].lower()


async def test_me_rejects_wrong_audience(app_client, token_factory) -> None:
    token = token_factory(
        sub=f"wrong-aud-{uuid.uuid4().hex[:6]}",
        azp="some-other-client",
        aud="some-other-client",
    )
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_me_rejects_wrong_issuer(app_client, app_env, token_factory) -> None:
    # Same key, wrong issuer — the token must fail signature+issuer checks.
    now = dt.datetime.now(dt.UTC)
    claims = {
        "sub": f"wrong-iss-{uuid.uuid4().hex[:6]}",
        "azp": "civic-resident",
        "iss": "https://evil.example/realms/other",
        "aud": "civic-resident",
        "exp": now + dt.timedelta(seconds=300),
    }
    token = jwt.encode(claims, app_env.rsa_keypair.private_pem, algorithm="RS256")
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_me_rejects_token_signed_by_unknown_key(app_client) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key

    other_key = generate_private_key(public_exponent=65537, key_size=2048)
    now = dt.datetime.now(dt.UTC)
    claims = {
        "sub": f"forged-{uuid.uuid4().hex[:6]}",
        "azp": "civic-resident",
        "iss": "http://localhost:8080/realms/synkra-civic",
        "aud": "civic-resident",
        "exp": now + dt.timedelta(seconds=300),
    }
    token = jwt.encode(
        claims,
        other_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        algorithm="RS256",
    )
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_me_returns_memberships_and_roles(
    app_client, token_factory, identity_seed, seeded
) -> None:
    token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["user_type"] == "staff"
    assert [m["tenant_id"] for m in body["memberships"]] == [str(seeded.tenant_a.id)]
    assert body["role_assignments"][0]["role"] == Role.MUNICIPAL_ADMIN


async def test_sakra_realm_role_marks_user_type_synkra(
    app_client, token_factory
) -> None:
    token = token_factory(
        sub=f"synkra-{uuid.uuid4().hex[:6]}",
        realm_roles=["synkra_super_admin"],
    )
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["user"]["user_type"] == "synkra"


async def test_staff_of_a_cannot_use_b_slug(
    app_client, token_factory, identity_seed, seeded
) -> None:
    # 404 (not 403): unknown slug and non-member slug are indistinguishable
    # (ADR-004, slug-enumeration decision).
    token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
    response = await app_client.get(
        "/api/v1/admin/departments",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Tenant-Slug": seeded.tenant_b.slug,
        },
    )
    assert response.status_code == 404


async def test_staff_and_admin_audiences_accepted(
    app_client, token_factory
) -> None:
    """Review B3.10: the backend serves resident, staff and admin clients —
    all three audiences must validate."""
    for aud in ("civic-staff", "civic-admin"):
        token = token_factory(sub=f"aud-{aud}-{uuid.uuid4().hex[:6]}", azp=aud, aud=aud)
        response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200, (aud, response.text)


async def test_unknown_audience_rejected(app_client, token_factory) -> None:
    token = token_factory(
        sub=f"aud-x-{uuid.uuid4().hex[:6]}",
        azp="unknown-client",
        aud="unknown-client",
    )
    response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_staff_without_membership_cannot_reach_tenant(
    app_client, token_factory, seeded
) -> None:
    token = token_factory(sub=f"outsider-{uuid.uuid4().hex[:8]}", azp="civic-staff")
    response = await app_client.get(
        "/api/v1/admin/departments",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Tenant-Slug": seeded.tenant_a.slug,
        },
    )
    assert response.status_code == 403


async def test_membership_without_role_gets_403(
    app_client, token_factory, migration_database, seeded
) -> None:
    """Membership alone grants nothing: the user resolves the tenant but
    the policy module refuses department:read."""
    sub = f"roleless-{uuid.uuid4().hex[:8]}"
    async with migration_database.session_factory() as s:
        user = User(keycloak_subject=sub, user_type="staff", email="roleless@a.gov")
        s.add(user)
        await s.flush()
        s.add(TenantMembership(user_id=user.id, tenant_id=seeded.tenant_a.id))
        await s.commit()

    token = token_factory(sub=sub, azp="civic-staff")
    response = await app_client.get(
        "/api/v1/admin/departments",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Tenant-Slug": seeded.tenant_a.slug,
        },
    )
    assert response.status_code == 403
    assert "Not allowed" in response.json()["detail"]


class TestEveryProtectedRouteHasAuthorizationCheck:
    async def test_all_api_v1_routes_carry_an_auth_dependency(self, app_env) -> None:
        """Every /api/v1 route must have an auth-marked dependency. A route
        may only opt out via the explicit allowlist (empty by design)."""
        public_paths: set[str] = set()

        def _auth_marked(dep) -> bool:
            # On the app the dependency is a resolved Dependant (.call); on
            # the original APIRouter it is still a raw Depends (.dependency).
            target = getattr(dep, "call", None) or getattr(dep, "dependency", None)
            return bool(getattr(target, "__synkra_auth__", False))

        checked = 0
        for router in app_env.app.state.protected_routers:
            for route in router.routes:
                if isinstance(route, APIRoute) and route.path.startswith("/api/v1"):
                    checked += 1
                    if route.path in public_paths:
                        continue
                    has_auth = any(_auth_marked(dep) for dep in route.dependencies)
                    assert has_auth, f"route {route.path} lacks an authorization check"
        assert checked >= 3, "expected at least the identity + admin routes to be checked"

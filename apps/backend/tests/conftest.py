"""Shared pytest fixtures.

Database strategy:
- CI / any environment with DATABASE_URL set uses that Postgres directly
  (as the migration role — superuser in CI service containers).
- Otherwise an embedded PostgreSQL (pgserver) is started for the session,
  so `pytest` needs no running services locally.

The schema is created with `alembic upgrade head` as the MIGRATION role.
The application then connects as the non-superuser, no-BYPASSRLS role
`synkra_app` (created by migration 0002) — the role every RLS test
exercises.

Redis strategy:
- REDIS_URL set (CI) → real Redis via the app's normal factory.
- Otherwise fakeredis is injected via create_app's redis_factory.

Everything runs in one session-scoped event loop and drives the app through
an httpx ASGI transport, so pooled connections never cross event loops.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url

from synkra_civic.shared.config import Settings

# pgserver logs each pg_ctl call at INFO; silence it (it also logs after the
# capture stream is closed at session teardown, producing logging errors).
logging.getLogger("pgserver").setLevel(logging.WARNING)

APP_ROLE = "synkra_app"
APP_ROLE_PASSWORD = "synkra_dev"  # migration 0002's dev default


@pytest.fixture(scope="session")
def database_url(tmp_path_factory) -> str:
    """Migration-role URL: DATABASE_URL from the environment, or an
    embedded PostgreSQL started for this test session."""
    url = os.getenv("DATABASE_URL")
    if url:
        return url

    import pgserver

    server = pgserver.get_server(tmp_path_factory.mktemp("pgdata-synkra"))
    uri = server.get_uri()
    if uri.startswith("postgresql://"):
        uri = uri.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif uri.startswith("postgres://"):
        uri = uri.replace("postgres://", "postgresql+asyncpg://", 1)
    return uri


@pytest.fixture(scope="session")
def migrated_db(database_url) -> SimpleNamespace:
    """Run all migrations, bootstrap the app-role password OUT-OF-BAND
    (migrations never set passwords), derive the app-role connection URL."""
    import asyncio

    from sqlalchemy import text as sa_text
    from sqlalchemy.ext.asyncio import create_async_engine

    os.environ["MIGRATION_DATABASE_URL"] = database_url
    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "migrations")
    command.upgrade(cfg, "head")

    async def _bootstrap() -> None:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    sa_text(f"ALTER ROLE {APP_ROLE} WITH LOGIN PASSWORD '{APP_ROLE_PASSWORD}'")
                )
        finally:
            await engine.dispose()

    asyncio.run(_bootstrap())

    app_url = make_url(database_url).set(username=APP_ROLE, password=APP_ROLE_PASSWORD)
    return SimpleNamespace(migration_url=database_url, app_url=str(app_url))


@pytest.fixture(scope="session")
def migration_database(migrated_db) -> SimpleNamespace:
    """Database handle for the migration role (owns schema; bypasses RLS as
    table owner/superuser — used for seeding in tests)."""
    from synkra_civic.shared.db import Database

    database = Database(Settings(database_url=migrated_db.migration_url, _env_file=None))
    database.init()
    return database


@pytest.fixture(scope="session")
def redis_factory():
    if os.getenv("REDIS_URL"):
        from synkra_civic.shared.redis_client import create_redis

        return create_redis

    from fakeredis import FakeAsyncRedis

    def fake_redis_factory(settings: Settings):
        return FakeAsyncRedis(decode_responses=True)

    return fake_redis_factory


@pytest.fixture(scope="session")
def app_settings(migrated_db) -> Settings:
    return Settings(
        database_url=migrated_db.app_url,
        redis_url=os.getenv("REDIS_URL", "redis://fakeredis/0"),
        platform_database_url=migrated_db.migration_url,
        _env_file=None,
    )


@pytest.fixture(scope="session")
async def app_env(app_settings, redis_factory, jwks_stub, rsa_keypair) -> SimpleNamespace:
    """App with its lifespan running, driven over an in-process ASGI transport."""
    from synkra_civic.main import create_app

    app: FastAPI = create_app(app_settings, redis_factory=redis_factory)
    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield SimpleNamespace(
            client=client,
            app=app,
            database=app.state.database,
            settings=app_settings,
            rsa_keypair=rsa_keypair,
        )


@pytest.fixture(scope="session")
async def app_client(app_env) -> AsyncClient:
    return app_env.client


# --------------------------------------------------------------------------
# Shared seed data (created via the migration role)
# --------------------------------------------------------------------------


@pytest.fixture(scope="session")
async def seeded(migration_database) -> SimpleNamespace:
    """Two tenants, one department each (test_tenancy_isolation asserts
    isolation against these)."""
    from synkra_civic.modules.tenancy.models import Department, Tenant

    async with migration_database.session_factory() as s:
        suffix = uuid.uuid4().hex[:8]
        tenant_a = Tenant(slug=f"isolation-a-{suffix}", name="Isolation Tenant A")
        tenant_b = Tenant(slug=f"isolation-b-{suffix}", name="Isolation Tenant B")
        s.add_all([tenant_a, tenant_b])
        await s.flush()
        dep_a = Department(
            tenant_id=tenant_a.id, slug="water", name="Water & Sanitation A", active=True
        )
        dep_b = Department(
            tenant_id=tenant_b.id, slug="water", name="Water & Sanitation B", active=True
        )
        s.add_all([dep_a, dep_b])
        await s.commit()
    return SimpleNamespace(tenant_a=tenant_a, tenant_b=tenant_b, dep_a=dep_a, dep_b=dep_b)


@pytest.fixture(scope="session")
async def identity_seed(migration_database, seeded) -> SimpleNamespace:
    """Staff users with memberships + municipal_admin assignments for the
    two seeded tenants, so API tests can authenticate with real tokens."""
    from synkra_civic.modules.identity.models import RoleAssignment, TenantMembership, User
    from synkra_civic.shared.rbac import Role

    async with migration_database.session_factory() as s:
        suffix = uuid.uuid4().hex[:8]
        staff_a = User(
            keycloak_subject=f"staff-a-{suffix}",
            user_type="staff",
            email="staff.a@tenant-a.gov",
            display_name="Staff A",
        )
        staff_b = User(
            keycloak_subject=f"staff-b-{suffix}",
            user_type="staff",
            email="staff.b@tenant-b.gov",
            display_name="Staff B",
        )
        s.add_all([staff_a, staff_b])
        await s.flush()
        s.add_all(
            [
                TenantMembership(user_id=staff_a.id, tenant_id=seeded.tenant_a.id),
                TenantMembership(user_id=staff_b.id, tenant_id=seeded.tenant_b.id),
                RoleAssignment(
                    tenant_id=seeded.tenant_a.id,
                    user_id=staff_a.id,
                    role=Role.MUNICIPAL_ADMIN,
                    scope_type="tenant",
                ),
                RoleAssignment(
                    tenant_id=seeded.tenant_b.id,
                    user_id=staff_b.id,
                    role=Role.MUNICIPAL_ADMIN,
                    scope_type="tenant",
                ),
            ]
        )
        await s.commit()
    return SimpleNamespace(staff_a=staff_a, staff_b=staff_b)


# --------------------------------------------------------------------------
# JWT test machinery: tokens are signed with a local RSA key and the app's
# JWKS lookup is pointed at it, so tests exercise the real validation path
# without a running Keycloak. Issuer/audience match the default Settings.
# --------------------------------------------------------------------------

ISSUER = "http://localhost:8080/realms/synkra-civic"
AUDIENCE = "civic-resident"  # Settings.keycloak_client_id default


@pytest.fixture(scope="session")
def rsa_keypair():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key

    key = generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    import jwt as _jwt

    public_jwk = json.loads(_jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return SimpleNamespace(private_pem=private_pem, public_jwk=public_jwk, key=key)


@pytest.fixture(scope="session")
def jwks_stub(rsa_keypair):
    """Serve the local public key instead of fetching Keycloak's JWKS."""
    import jwt

    from synkra_civic.shared import security

    class StubSigningKey:
        key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(rsa_keypair.public_jwk))

    class StubJWKS:
        def get_signing_key_from_jwt(self, _token: str) -> StubSigningKey:
            return StubSigningKey()

    original = security.get_jwks_client
    security.reset_jwks_client()
    security.get_jwks_client = lambda settings: StubJWKS()  # type: ignore[assignment]
    yield
    security.get_jwks_client = original  # type: ignore[assignment]
    security.reset_jwks_client()


@pytest.fixture(scope="session")
async def token_factory(app_env):
    """Bearer-token minting helper: token(sub=..., azp=..., email=...)."""
    import datetime as dt

    import jwt

    def mint(
        *,
        sub: str,
        azp: str = AUDIENCE,
        aud: str = AUDIENCE,
        email: str | None = None,
        name: str | None = None,
        realm_roles: list[str] | None = None,
        expires_in: int = 300,
        issued_at: dt.datetime | None = None,
    ) -> str:
        now = issued_at or dt.datetime.now(dt.UTC)
        claims: dict = {
            "sub": sub,
            "azp": azp,
            "iss": ISSUER,
            "aud": aud,
            "exp": now + dt.timedelta(seconds=expires_in),
            "iat": now,
        }
        if email:
            claims["email"] = email
        if name:
            claims["name"] = name
            claims["preferred_username"] = name
        if realm_roles:
            claims["realm_access"] = {"roles": realm_roles}
        return jwt.encode(claims, app_env.rsa_keypair.private_pem, algorithm="RS256")

    return mint

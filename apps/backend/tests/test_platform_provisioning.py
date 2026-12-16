"""Platform provisioning tests (PR-006)."""

from __future__ import annotations

import os
import uuid

import pytest
import sqlalchemy as sa


def _super_admin_headers(token_factory) -> dict:
    token = token_factory(
        sub=f"synkra-{uuid.uuid4().hex[:6]}", realm_roles=["synkra_super_admin"]
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
async def provisioned(app_client, token_factory) -> dict:
    slug = f"prov-{uuid.uuid4().hex[:8]}"
    admin_token = token_factory(
        sub=f"synkra-{uuid.uuid4().hex[:6]}", realm_roles=["synkra_super_admin"]
    )
    response = await app_client.post(
        "/api/v1/platform/tenants",
        json={
            "slug": slug,
            "name": "Provisioned City",
            "admin_keycloak_subject": f"admin-{uuid.uuid4().hex[:8]}",
            "admin_email": "city.admin@prov.gov",
            "admin_display_name": "City Admin",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["slug"] == slug
    return body


async def test_two_tenants_provision_end_to_end(
    app_client, token_factory, migration_database, provisioned, seeded
) -> None:
    """The PR-006 'done' criterion: two tenants can be provisioned end-to-end
    (here: one seeded by the endpoint + the two isolation seed tenants)."""
    second = await app_client.post(
        "/api/v1/platform/tenants",
        json={
            "slug": f"prov2-{uuid.uuid4().hex[:8]}",
            "name": "Second City",
            "admin_keycloak_subject": f"admin2-{uuid.uuid4().hex[:8]}",
        },
        headers=_super_admin_headers(token_factory),
    )
    assert second.status_code == 201

    async with migration_database.session_factory() as s:
        slugs = (
            await s.execute(sa.text("SELECT slug FROM tenant ORDER BY created_at"))
        ).scalars().all()
    assert len(slugs) >= 3, f"tenants after provisioning: {sorted(slugs)}"


async def test_provisioning_seeds_config_and_admin(
    app_client, token_factory, migration_database, provisioned
) -> None:
    from sqlalchemy import text

    async with migration_database.session_factory() as s:
        tenant_id = provisioned["tenant_id"]
        config = (
            await s.execute(
                text(
                    "SELECT version, config FROM municipality_config "
                    "WHERE tenant_id = :tid ORDER BY version"
                ),
                {"tid": uuid.UUID(tenant_id)},
            )
        ).all()
        assert config, "default config version must be seeded"
        assert config[0].version == 1

        admin = (
            await s.execute(
                text(
                    "SELECT role FROM role_assignment "
                    "WHERE tenant_id = :tid AND role = 'municipal_admin'"
                ),
                {"tid": uuid.UUID(tenant_id)},
            )
        ).scalar_one_or_none()
        assert admin == "municipal_admin"


async def test_non_platform_admin_gets_403(
    app_client, token_factory, identity_seed, seeded
) -> None:
    token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
    response = await app_client.post(
        "/api/v1/platform/tenants",
        json={
            "slug": f"nope-{uuid.uuid4().hex[:6]}",
            "name": "Nope City",
            "admin_keycloak_subject": "x",
        },
        headers={"Authorization": f"Bearer {token}", "X-Tenant-Slug": seeded.tenant_a.slug},
    )
    assert response.status_code == 403


async def test_duplicate_slug_gets_409(
    app_client, token_factory, provisioned
) -> None:
    response = await app_client.post(
        "/api/v1/platform/tenants",
        json={
            "slug": provisioned["slug"],
            "name": "Duplicate",
            "admin_keycloak_subject": "x",
        },
        headers=_super_admin_headers(token_factory),
    )
    assert response.status_code == 409


async def test_provisioning_is_audited(
    app_client, token_factory, migration_database, provisioned
) -> None:
    from sqlalchemy import text

    async with migration_database.session_factory() as s:
        actions = (
            await s.execute(text("SELECT DISTINCT action FROM audit_log WHERE tenant_id IS NULL"))
        ).scalars().all()
    assert "tenant.provisioned" in actions


class TestProvisioningAtomicityAndFailClosed:
    async def test_provisioning_failure_leaves_no_tenant_and_no_audit(
        self, app_client, token_factory, monkeypatch, migration_database
    ) -> None:
        """Review B5.21: tenant creation and its audit entries are one
        transaction — a failure leaves neither."""
        import sqlalchemy as sa

        from synkra_civic.modules.audit import service as audit_service

        slug = f"atomic-{uuid.uuid4().hex[:8]}"
        calls = {"n": 0}
        real_record = audit_service.record

        async def failing_record(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] >= 2:  # fail on the second audit write
                raise RuntimeError("injected audit failure")
            return await real_record(*args, **kwargs)

        monkeypatch.setattr(audit_service, "record", failing_record)

        admin_token = token_factory(
            sub=f"synkra-{uuid.uuid4().hex[:6]}", realm_roles=["synkra_super_admin"]
        )
        with pytest.raises(RuntimeError, match="injected audit failure"):
            await app_client.post(
                "/api/v1/platform/tenants",
                json={
                    "slug": slug,
                    "name": "Atomic City",
                    "admin_keycloak_subject": f"admin-{uuid.uuid4().hex[:8]}",
                },
                headers={"Authorization": f"Bearer {admin_token}"},
            )

        async with migration_database.session_factory() as s:
            tenant_count = (
                await s.execute(
                    sa.text("SELECT count(*) FROM tenant WHERE slug = :slug"), {"slug": slug}
                )
            ).scalar_one()
            audit_count = (
                await s.execute(
                    sa.text("SELECT count(*) FROM audit_log WHERE metadata->>'slug' = :slug"),
                    {"slug": slug},
                )
            ).scalar_one()
        assert tenant_count == 0, "no tenant row may survive a failed provisioning"
        assert audit_count == 0, "no audit row may survive a failed provisioning"

    async def test_platform_endpoints_fail_closed_without_url(
        self, database_url, redis_factory, jwks_stub, rsa_keypair
    ) -> None:
        """Review B5.23: without PLATFORM_DATABASE_URL the platform router
        is not mounted — never a fallback to the tenant app role."""
        from httpx import ASGITransport, AsyncClient

        from synkra_civic.main import create_app
        from synkra_civic.shared.config import Settings

        settings = Settings(
            database_url=database_url,
            redis_url=os.getenv("REDIS_URL", "redis://fakeredis/0"),
            platform_database_url=None,
            _env_file=None,
        )
        app = create_app(settings, redis_factory=redis_factory)
        assert "platform" not in getattr(app.state, "protected_routers", [])
        async with app.router.lifespan_context(app), AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.post(
                "/api/v1/platform/tenants",
                json={"slug": "x", "name": "X", "admin_keycloak_subject": "s"},
            )
        assert response.status_code == 404

    async def test_seed_requires_platform_url(self, monkeypatch) -> None:
        """Review B5.24: seed fails fast without a platform/migration URL."""
        from synkra_civic import seed_demo

        monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
        monkeypatch.delenv("PLATFORM_DATABASE_URL", raising=False)
        with pytest.raises(RuntimeError, match="MIGRATION_DATABASE_URL"):
            await seed_demo.seed()

    async def test_seed_creates_two_demo_tenants(self, migrated_db) -> None:
        import sqlalchemy as sa

        from synkra_civic import seed_demo

        os.environ.setdefault("MIGRATION_DATABASE_URL", migrated_db.migration_url)
        seeded_ids = await seed_demo.seed()
        assert len(seeded_ids) == 2
        async with migration_database_session(migrated_db) as s:
            slugs = (
                await s.execute(sa.text("SELECT slug FROM tenant WHERE slug LIKE 'demo-%'"))
            ).scalars().all()
        assert set(slugs) == {"demo-riverside", "demo-harbourcity"}


def migration_database_session(migrated_db):
    from synkra_civic.shared.config import Settings
    from synkra_civic.shared.db import Database

    database = Database(Settings(database_url=migrated_db.migration_url, _env_file=None))
    database.init()
    return database.session_factory()

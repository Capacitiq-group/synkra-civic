"""Platform provisioning tests (PR-006)."""

from __future__ import annotations

import uuid

import pytest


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
    app_client, token_factory, migration_database, provisioned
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
        headers={
            "Authorization": f"Bearer {token_factory(sub=f'synkra-{uuid.uuid4().hex[:6]}', realm_roles=['synkra_super_admin'])}"
        },
    )
    assert second.status_code == 201

    async with migration_database.session_factory() as s:
        count = (await s.execute(__import__("sqlalchemy").text("SELECT count(*) FROM tenant"))).scalar_one()
    assert count >= 3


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
                    "SELECT role FROM role_assignment WHERE tenant_id = :tid AND role = 'municipal_admin'"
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
        headers={
            "Authorization": f"Bearer {token_factory(sub=f'synkra-{uuid.uuid4().hex[:6]}', realm_roles=['synkra_super_admin'])}"
        },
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

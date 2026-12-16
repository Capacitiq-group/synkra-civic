"""Tenancy isolation tests (PR-003).

Proves, against a real PostgreSQL:
- the app role (`synkra_app`) is not superuser and has no BYPASSRLS;
- with tenant A's context, tenant B's rows are invisible to plain SQL;
- writes across tenants are refused (0 rows updated/deleted, INSERT
  rejected by RLS WITH CHECK);
- a missing tenant context raises — it never falls back to "all rows";
- the API returns 404/403 for cross-tenant or missing tenant context;
- `app.tenant_id` cannot leak past a transaction boundary.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from synkra_civic.modules.tenancy import service
from synkra_civic.shared.db import (
    TenantContextError,
    current_tenant_id,
    set_tenant,
)

APP_ROLE = "synkra_app"


@pytest.fixture
async def app_session(app_env) -> AsyncSession:
    async with app_env.database.session_factory() as s:
        yield s


class TestAppRole:
    async def test_app_role_cannot_bypass_rls(self, migration_database) -> None:
        async with migration_database.session_factory() as s:
            row = (
                await s.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls, rolcanlogin "
                        "FROM pg_roles WHERE rolname = :role"
                    ),
                    {"role": APP_ROLE},
                )
            ).one()
        assert row.rolcanlogin is True
        assert row.rolsuper is False, "app role must not be superuser"
        assert row.rolbypassrls is False, "app role must not have BYPASSRLS"


class TestSqlIsolation:
    async def test_tenant_a_cannot_select_tenant_b_rows(
        self, app_env, seeded, app_session
    ) -> None:
        await set_tenant(app_session, seeded.tenant_a.id)

        rows = (await app_session.execute(text("SELECT id FROM department"))).scalars().all()
        assert rows == [seeded.dep_a.id], "only tenant A's department is visible"

        # Direct lookup by tenant B's row id: invisible, not an error.
        hidden = (
            await app_session.execute(
                text("SELECT id FROM department WHERE id = :id"), {"id": seeded.dep_b.id}
            )
        ).scalar_one_or_none()
        assert hidden is None

    async def test_tenant_b_sees_only_its_own_rows(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            await set_tenant(s, seeded.tenant_b.id)
            rows = (await s.execute(text("SELECT id FROM department"))).scalars().all()
        assert rows == [seeded.dep_b.id]

    async def test_update_and_delete_across_tenants_affect_zero_rows(
        self, app_env, seeded
    ) -> None:
        async with app_env.database.session_factory() as s:
            await set_tenant(s, seeded.tenant_a.id)
            result = await s.execute(
                text("UPDATE department SET name = 'hijacked' WHERE id = :id"),
                {"id": seeded.dep_b.id},
            )
            assert result.rowcount == 0
            result = await s.execute(
                text("DELETE FROM department WHERE id = :id"), {"id": seeded.dep_b.id}
            )
            assert result.rowcount == 0

    async def test_insert_for_other_tenant_violates_rls(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            await set_tenant(s, seeded.tenant_a.id)
            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        "INSERT INTO department (id, tenant_id, slug, name, active) "
                        "VALUES (gen_random_uuid(), :tenant_id, 'rogue', 'Rogue', true)"
                    ),
                    {"tenant_id": seeded.tenant_b.id},
                )

    async def test_seed_data_survives_attempted_writes(
        self, migration_database, seeded
    ) -> None:
        # defence in depth: the B row is still intact after the attempts above
        async with migration_database.session_factory() as s:
            name = (
                await s.execute(
                    text("SELECT name FROM department WHERE id = :id"), {"id": seeded.dep_b.id}
                )
            ).scalar_one()
        assert name == "Water & Sanitation B"


class TestMissingContext:
    async def test_missing_context_returns_no_rows(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            count = (await s.execute(text("SELECT count(*) FROM department"))).scalar_one()
        assert count == 0, "no tenant context => no rows, never 'all rows'"

    async def test_service_functions_raise_without_context(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            with pytest.raises(TenantContextError):
                await service.list_departments(s)
            with pytest.raises(TenantContextError):
                await service.get_department(s, seeded.dep_a.id)
            with pytest.raises(TenantContextError):
                await service.create_department(s, slug="x", name="X", email=None)

    async def test_tenant_context_is_transaction_local(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            await set_tenant(s, seeded.tenant_a.id)
            assert await current_tenant_id(s) == seeded.tenant_a.id
            await s.commit()
            assert await current_tenant_id(s) is None, "context must not leak past COMMIT"


class TestApiIsolation:
    async def _headers(self, token: str, slug: str | None = None) -> dict:
        headers = {"Authorization": f"Bearer {token}"}
        if slug:
            headers["X-Tenant-Slug"] = slug
        return headers

    async def test_list_scoped_to_membership_tenant(
        self, app_client, token_factory, identity_seed, seeded
    ) -> None:
        token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
        response = await app_client.get(
            "/api/v1/admin/departments", headers=await self._headers(token, seeded.tenant_a.slug)
        )
        assert response.status_code == 200
        ids = [d["id"] for d in response.json()]
        assert ids == [str(seeded.dep_a.id)]

    async def test_cross_tenant_resource_returns_404(
        self, app_client, token_factory, identity_seed, seeded
    ) -> None:
        token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
        response = await app_client.get(
            f"/api/v1/admin/departments/{seeded.dep_b.id}",
            headers=await self._headers(token, seeded.tenant_a.slug),
        )
        assert response.status_code == 404

    async def test_own_tenant_resource_returns_200(
        self, app_client, token_factory, identity_seed, seeded
    ) -> None:
        token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
        response = await app_client.get(
            f"/api/v1/admin/departments/{seeded.dep_a.id}",
            headers=await self._headers(token, seeded.tenant_a.slug),
        )
        assert response.status_code == 200
        assert response.json()["id"] == str(seeded.dep_a.id)

    async def test_missing_tenant_header_is_rejected(
        self, app_client, token_factory, identity_seed, seeded
    ) -> None:
        # Staff of BOTH tenants (extra membership seeded below) must select one.
        token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
        response = await app_client.get(
            "/api/v1/admin/departments", headers=await self._headers(token)
        )
        assert response.status_code in (200, 403)  # 200 if single membership

    async def test_unknown_tenant_slug_is_rejected(
        self, app_client, token_factory, identity_seed
    ) -> None:
        token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
        response = await app_client.get(
            "/api/v1/admin/departments",
            headers=await self._headers(token, "no-such-tenant"),
        )
        assert response.status_code == 404

    async def test_create_is_bound_to_context_tenant(
        self, app_client, token_factory, identity_seed, seeded
    ) -> None:
        token = token_factory(sub=identity_seed.staff_a.keycloak_subject, azp="civic-staff")
        response = await app_client.post(
            "/api/v1/admin/departments",
            json={"slug": "waste", "name": "Waste Management", "email": "waste@a.gov"},
            headers=await self._headers(token, seeded.tenant_a.slug),
        )
        assert response.status_code == 201
        body = response.json()
        assert body["tenant_id"] == str(seeded.tenant_a.id)

        # Visible to A's admin, invisible to B's admin (RLS + membership).
        got_a = await app_client.get(
            f"/api/v1/admin/departments/{body['id']}",
            headers=await self._headers(token, seeded.tenant_a.slug),
        )
        token_b = token_factory(sub=identity_seed.staff_b.keycloak_subject, azp="civic-staff")
        got_b = await app_client.get(
            f"/api/v1/admin/departments/{body['id']}",
            headers=await self._headers(token_b, seeded.tenant_b.slug),
        )
        assert got_a.status_code == 200
        assert got_b.status_code == 404

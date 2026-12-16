"""Audit tests (PR-005).

Covers the brief's requirements:
- an audit entry exists for each covered action (login success/failure,
  user provisioning, membership change, role assignment change, config
  change);
- UPDATE and DELETE on audit_log fail for the app role AND even the
  migration role (the append-only trigger);
- the per-tenant hash chain verifies, and tampering is detected;
- tenant A cannot see tenant B's audit rows, and platform events
  (tenant_id NULL) are invisible to tenant sessions.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from synkra_civic.modules.audit import service as audit_service
from synkra_civic.modules.identity import service as identity_service
from synkra_civic.modules.identity.models import User
from synkra_civic.modules.tenancy import service as tenancy_service
from synkra_civic.shared.rbac import Role


async def _actions(session) -> list[str]:
    result = await session.execute(
        text("SELECT action FROM audit_log ORDER BY id ASC")
    )
    return [r[0] for r in result]


class TestCoveredActions:
    async def test_login_events_are_security_logs_not_audit_rows(
        self, app_client, token_factory, migration_database
    ) -> None:
        """Review B4.15: unauthenticated failures never write audit rows
        (the platform chain must not be a hot-path DoS target) — structured
        security logs instead."""
        from structlog.testing import capture_logs

        login_token = token_factory(sub=f"audit-login-{uuid.uuid4().hex[:6]}")
        with capture_logs() as cap:
            ok = await app_client.get(
                "/api/v1/me", headers={"Authorization": f"Bearer {login_token}"}
            )
            bad = await app_client.get(
                "/api/v1/me", headers={"Authorization": "Bearer garbage"}
            )
        assert ok.status_code == 200
        assert bad.status_code == 401
        failure_events = [e for e in cap if e.get("event") == "auth.login_failure"]
        assert failure_events and failure_events[0].get("reason")
        assert any(e.get("event") == "auth.login_success" for e in cap)

        async with migration_database.session_factory() as s:
            actions = await _actions(s)
        assert "auth.login_success" not in actions
        assert "auth.login_failure" not in actions

    async def test_provisioning_audited(
        self, app_client, token_factory, migration_database
    ) -> None:
        token = token_factory(
            sub=f"audit-provision-{uuid.uuid4().hex[:6]}", email="p@example.org"
        )
        response = await app_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200

        async with migration_database.session_factory() as s:
            actions = await _actions(s)
        assert "identity.user_provisioned" in actions

    async def test_membership_and_role_changes_audited(
        self, migration_database, seeded, app_env
    ) -> None:
        async with migration_database.session_factory() as s:
            user = User(
                keycloak_subject=f"audit-target-{uuid.uuid4().hex[:6]}",
                user_type="staff",
                email="target@city.gov",
            )
            s.add(user)
            await s.flush()

            await identity_service.assign_membership(
                s, user=user, tenant_id=seeded.tenant_a.id
            )
            await identity_service.assign_role(
                s,
                user=user,
                tenant_id=seeded.tenant_a.id,
                role=Role.DEPARTMENT_HEAD,
                scope_type="department",
                scope_id=seeded.dep_a.id,
            )
            await s.commit()

            actions = await _actions(s)
        assert "identity.membership_changed" in actions
        assert "identity.role_assigned" in actions

    async def test_configuration_change_audited(
        self, app_env, migration_database, seeded, app_client, token_factory, identity_seed
    ) -> None:
        # config change performed by tenant A's admin (identity_seed.staff_a)
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            row = await tenancy_service.save_config_version(
                s, tenant_id=seeded.tenant_a.id, config={"sla_days": 5}
            )
            await s.commit()
            assert row.version == 1

        async with migration_database.session_factory() as s:
            actions = await _actions(s)
        assert "config.updated" in actions


class TestAppendOnly:
    async def test_app_role_cannot_update_or_delete(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="test",
                action="audit.test",
                resource_type="test",
                tenant_id=seeded.tenant_a.id,
            )
            await s.commit()

            # Row visible under tenant A's context -> the revoked UPDATE/DELETE
            # privilege is what refuses the command.
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            with pytest.raises(DBAPIError):
                await s.execute(text("UPDATE audit_log SET action = 'tampered'"))
            with pytest.raises(DBAPIError):
                await s.execute(text("DELETE FROM audit_log"))
            await s.rollback()

    async def test_owner_is_blocked_by_trigger_too(self, migration_database) -> None:
        # Even the table owner (migration role) hits the append-only trigger.
        async with migration_database.session_factory() as s:
            with pytest.raises(DBAPIError):
                await s.execute(text("UPDATE audit_log SET action = 'tampered'"))
            with pytest.raises(DBAPIError):
                await s.execute(text("DELETE FROM audit_log"))
            await s.rollback()


class TestHashChain:
    async def test_chain_verifies_for_tenant(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            for i in range(3):
                await audit_service.record(
                    s,
                    actor_type="system",
                    actor_id=f"chain-{i}",
                    action="audit.chain",
                    resource_type="test",
                    tenant_id=seeded.tenant_a.id,
                    metadata={"i": i},
                )
            await s.commit()

            ok, bad_id = await audit_service.verify_chain(s, seeded.tenant_a.id)
        assert ok is True
        assert bad_id is None

    async def test_platform_chain_verifies(self, migration_database) -> None:
        # Platform rows are writable only from a non-app connection (B4.15).
        async with migration_database.session_factory() as s:
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="platform-test",
                action="audit.platform",
                resource_type="test",
                tenant_id=None,
            )
            await s.commit()
            ok, bad_id = await audit_service.verify_chain(s, None)
        assert ok is True

    async def test_tampering_is_detected(self, app_env, seeded, migration_database) -> None:
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="victim",
                action="audit.original",
                resource_type="test",
                tenant_id=seeded.tenant_a.id,
            )
            await s.commit()

        # Disable the append-only trigger (owner power, granted to nobody in
        # normal operation), tamper in its own session, re-enable.
        async with migration_database.session_factory() as s:
            await s.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only"))
            result = await s.execute(
                text("UPDATE audit_log SET action = 'forged' WHERE actor_id = 'victim'")
            )
            assert result.rowcount == 1, "tamper UPDATE must actually change the row"
            await s.commit()
            await s.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only"))
            await s.commit()
        await migration_database.engine.dispose()

        async with migration_database.session_factory() as s:
            stored = (
                await s.execute(
                    text("SELECT action, hash FROM audit_log WHERE actor_id = 'victim'")
                )
            ).one()
            assert stored.action == "forged", "tampered value must be visible"
            ok, bad_id = await audit_service.verify_chain(s, seeded.tenant_a.id)
        assert ok is False
        assert bad_id is not None


class TestCrossTenantInvisibility:
    async def test_tenant_a_cannot_see_b_or_platform_rows(
        self, app_env, migration_database, seeded
    ) -> None:
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="a-event",
                action="audit.a",
                resource_type="test",
                tenant_id=seeded.tenant_a.id,
            )
            await s.commit()
        # B's and platform rows are seeded by the migration role: an app
        # session has no authority to write them.
        async with migration_database.session_factory() as s:
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="b-event",
                action="audit.b",
                resource_type="test",
                tenant_id=seeded.tenant_b.id,
            )
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="platform-event",
                action="audit.platform",
                resource_type="test",
                tenant_id=None,
            )
            await s.commit()

        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            rows = (
                await s.execute(text("SELECT actor_id FROM audit_log ORDER BY id DESC"))
            ).scalars().all()
            assert "b-event" not in rows
            assert "platform-event" not in rows
            assert "a-event" in rows


class TestAuditEndpoint:
    async def test_auditor_role_reads_paginated(
        self, app_client, token_factory, migration_database, seeded
    ) -> None:
        # auditor of tenant A
        sub = f"auditor-{uuid.uuid4().hex[:6]}"
        async with migration_database.session_factory() as s:
            user = User(keycloak_subject=sub, user_type="staff", email="auditor@a.gov")
            s.add(user)
            await s.flush()
            await identity_service.assign_membership(s, user=user, tenant_id=seeded.tenant_a.id)
            await identity_service.assign_role(
                s, user=user, tenant_id=seeded.tenant_a.id, role=Role.AUDITOR
            )
            await s.commit()

        token = token_factory(sub=sub, azp="civic-staff")
        response = await app_client.get(
            "/api/v1/admin/audit?limit=10&offset=0",
            headers={"Authorization": f"Bearer {token}", "X-Tenant-Slug": seeded.tenant_a.slug},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["limit"] == 10
        assert all(item["tenant_id"] == str(seeded.tenant_a.id) for item in body["items"])

    async def test_non_auditor_gets_403(
        self, app_client, token_factory, migration_database, seeded
    ) -> None:
        # supervisor has membership + role but no audit:read
        sub = f"supervisor-{uuid.uuid4().hex[:6]}"
        async with migration_database.session_factory() as s:
            user = User(keycloak_subject=sub, user_type="staff", email="sup@a.gov")
            s.add(user)
            await s.flush()
            await identity_service.assign_membership(s, user=user, tenant_id=seeded.tenant_a.id)
            await identity_service.assign_role(
                s, user=user, tenant_id=seeded.tenant_a.id, role=Role.SUPERVISOR
            )
            await s.commit()

        token = token_factory(sub=sub, azp="civic-staff")
        response = await app_client.get(
            "/api/v1/admin/audit",
            headers={"Authorization": f"Bearer {token}", "X-Tenant-Slug": seeded.tenant_a.slug},
        )
        assert response.status_code == 403


class TestHashNormalisationAndIntegrity:
    async def test_chain_verifies_on_non_utc_session(
        self, app_env, seeded
    ) -> None:
        """Review B4.13: verification must not depend on the DB session
        TimeZone (Africa/Johannesburg = UTC+2)."""
        async with app_env.database.session_factory() as s:
            await s.execute(text("SET TIME ZONE 'Africa/Johannesburg'"))
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            for i in range(2):
                await audit_service.record(
                    s,
                    actor_type="system",
                    actor_id=f"tz-{i}",
                    action="audit.tz",
                    resource_type="test",
                    tenant_id=seeded.tenant_a.id,
                )
            await s.commit()

            ok, bad_id = await audit_service.verify_chain(s, seeded.tenant_a.id)
            assert ok is True, bad_id

        # fresh session (default timezone) verifies the same chain
        async with app_env.database.session_factory() as s:
            ok, bad_id = await audit_service.verify_chain(s, seeded.tenant_a.id)
        assert ok is True, bad_id

    async def test_tenant_delete_with_audit_rows_is_restricted(
        self, app_env, seeded, migration_database
    ) -> None:
        """Review B4.14: audit_log.tenant_id is ON DELETE RESTRICT — deleting
        a tenant that still has audit rows fails (offboarding archives
        first, see docs/architecture/audit-notes.md)."""
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            await audit_service.record(
                s,
                actor_type="system",
                actor_id="restrict-test",
                action="audit.restrict",
                resource_type="test",
                tenant_id=seeded.tenant_a.id,
            )
            await s.commit()

        async with migration_database.session_factory() as s:
            with pytest.raises(DBAPIError):
                await s.execute(
                    text("DELETE FROM tenant WHERE id = :tid"), {"tid": seeded.tenant_a.id}
                )
            await s.rollback()

    async def test_audit_read_event_is_recorded(
        self, app_client, token_factory, migration_database, seeded
    ) -> None:
        """Review B4.18: reading the audit trail is itself audited."""
        sub = f"auditor-read-{uuid.uuid4().hex[:6]}"
        async with migration_database.session_factory() as s:
            user = User(keycloak_subject=sub, user_type="staff", email="ar@a.gov")
            s.add(user)
            await s.flush()
            await identity_service.assign_membership(s, user=user, tenant_id=seeded.tenant_a.id)
            await identity_service.assign_role(
                s, user=user, tenant_id=seeded.tenant_a.id, role=Role.AUDITOR
            )
            await s.commit()

        token = token_factory(sub=sub, azp="civic-staff")
        response = await app_client.get(
            "/api/v1/admin/audit?limit=5",
            headers={"Authorization": f"Bearer {token}", "X-Tenant-Slug": seeded.tenant_a.slug},
        )
        assert response.status_code == 200

        async with migration_database.session_factory() as s:
            rows = (
                await s.execute(
                    text(
                        "SELECT action FROM audit_log WHERE tenant_id = :tid "
                        "AND action = 'audit.read'"
                    ),
                    {"tid": seeded.tenant_a.id},
                )
            ).scalars().all()
        assert rows, "audit.read must appear in the tenant chain"

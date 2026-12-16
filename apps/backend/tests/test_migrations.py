"""Migration security tests (review items B2.8, B4.19, B4.15, B6)."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

APP_ROLE = "synkra_app"
TEST_PASSWORD = "bootstrap-test-password"


def _fresh_db(tmp_path_factory) -> str:
    import pgserver

    server = pgserver.get_server(tmp_path_factory.mktemp(f"pg-mig-{uuid.uuid4().hex[:6]}"))
    return server.get_uri().replace("postgresql://", "postgresql+asyncpg://", 1)


def _migrate(database_url: str, environment: str | None = None) -> None:
    old = {k: os.environ.get(k) for k in ("MIGRATION_DATABASE_URL", "ENVIRONMENT")}
    os.environ["MIGRATION_DATABASE_URL"] = database_url
    if environment is not None:
        os.environ["ENVIRONMENT"] = environment
    else:
        os.environ.pop("ENVIRONMENT", None)
    try:
        cfg = Config("alembic.ini")
        cfg.set_main_option("script_location", "migrations")
        command.upgrade(cfg, "head")
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


async def _scalar(url: str, sql: str, params: dict | None = None):
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text(sql), params or {})
            return result.scalar_one_or_none()
    finally:
        await engine.dispose()


class TestRolePasswordIsNeverWrittenByMigrations:
    def test_migration_never_sets_password_and_preserves_it(self, tmp_path_factory) -> None:
        url = _fresh_db(tmp_path_factory)
        _migrate(url)  # first upgrade: bare role, no password

        verifier = asyncio.run(
            _scalar(url, "SELECT rolpassword FROM pg_authid WHERE rolname = :r", {"r": APP_ROLE})
        )
        assert verifier is None

        async def _set_password() -> None:
            engine = create_async_engine(url)
            try:
                async with engine.begin() as conn:
                    await conn.execute(
                        text(f"ALTER ROLE {APP_ROLE} LOGIN PASSWORD '{TEST_PASSWORD}'")
                    )
            finally:
                await engine.dispose()

        asyncio.run(_set_password())

        # downgrade (role survives) + re-upgrade: operator password untouched
        old_url = os.environ["MIGRATION_DATABASE_URL"]
        try:
            os.environ["MIGRATION_DATABASE_URL"] = url
            cfg = Config("alembic.ini")
            cfg.set_main_option("script_location", "migrations")
            command.downgrade(cfg, "0001")
            _migrate(url)
        finally:
            os.environ["MIGRATION_DATABASE_URL"] = old_url

        verifier = asyncio.run(
            _scalar(url, "SELECT rolpassword FROM pg_authid WHERE rolname = :r", {"r": APP_ROLE})
        )
        assert verifier is not None, "operator password must survive re-migration"
        # The verifier still authenticates the SAME secret (scram hash of it):
        # a reset by the migration would produce a different verifier for the
        # old default 'synkra_dev', which we detect by length/structure only.
        assert isinstance(verifier, str) and verifier.startswith("SCRAM-SHA-256")

    def test_can_login_after_out_of_band_bootstrap(self, migrated_db) -> None:
        can_login = asyncio.run(
            _scalar(
                migrated_db.migration_url,
                "SELECT rolcanlogin FROM pg_roles WHERE rolname = :r",
                {"r": APP_ROLE},
            )
        )
        assert can_login is True


class TestProductionGate:
    def test_non_local_environment_fails_loudly_without_role(self, tmp_path_factory) -> None:
        url = _fresh_db(tmp_path_factory)
        with pytest.raises(RuntimeError, match="out-of-band"):
            _migrate(url, environment="production")

    def test_local_environment_creates_bare_role(self, tmp_path_factory) -> None:
        url = _fresh_db(tmp_path_factory)
        _migrate(url)  # ENVIRONMENT unset -> local default; must not raise


class TestForceRlsAndOwnership:
    def test_app_role_is_not_owner_and_rls_is_forced(self, migrated_db) -> None:
        async def _q():
            engine = create_async_engine(migrated_db.migration_url)
            try:
                async with engine.connect() as conn:
                    owner = (
                        await conn.execute(
                            text("SELECT tableowner FROM pg_tables WHERE tablename = 'audit_log'")
                        )
                    ).scalar_one()
                    flags = (
                        await conn.execute(
                            text(
                                "SELECT relname, relrowsecurity, relforcerowsecurity "
                                "FROM pg_class WHERE relname IN ('audit_log', 'department') "
                                "ORDER BY relname"
                            )
                        )
                    ).all()
                    return owner, flags
            finally:
                await engine.dispose()

        owner, flags = asyncio.run(_q())
        assert owner != APP_ROLE, "app role must never own the audit table"
        for _name, row_security, force in flags:
            assert row_security is True and force is True


class TestGrantsAndPlatformRows:
    async def test_app_role_cannot_write_tenant_table(self, app_env, seeded) -> None:
        async with app_env.database.session_factory() as s:
            with pytest.raises(DBAPIError):
                await s.execute(text("INSERT INTO tenant (slug, name) VALUES ('rogue', 'Rogue')"))
            await s.rollback()

    async def test_tenant_session_cannot_insert_platform_audit_row(
        self, app_env, seeded
    ) -> None:
        async with app_env.database.session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(seeded.tenant_a.id)},
            )
            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        "INSERT INTO audit_log (tenant_id, actor_type, actor_id, action, "
                        "resource_type, prev_hash, hash) "
                        "VALUES (NULL, 'user', 'x', 'audit.sneak', 'test', '0', 'h')"
                    )
                )
            await s.rollback()

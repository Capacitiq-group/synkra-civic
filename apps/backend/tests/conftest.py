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

import logging
import os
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
    """Run all migrations, then derive the app-role connection URL."""
    os.environ["MIGRATION_DATABASE_URL"] = database_url
    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "migrations")
    command.upgrade(cfg, "head")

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
        _env_file=None,
    )


@pytest.fixture(scope="session")
async def app_env(app_settings, redis_factory) -> SimpleNamespace:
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
        )


@pytest.fixture(scope="session")
async def app_client(app_env) -> AsyncClient:
    return app_env.client

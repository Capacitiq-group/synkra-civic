"""Seed script: two demo tenants for local development and tests.

Run from apps/backend:

    uv run python -m synkra_civic.seed_demo

Uses the platform connection (MIGRATION_DATABASE_URL / DATABASE_URL), so it
runs outside the tenant app role; every write is audited.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import cast

from sqlalchemy import text

from synkra_civic.shared.config import Settings
from synkra_civic.shared.db import Database
from synkra_civic.shared.logging import configure_logging, get_logger

logger = get_logger(__name__)

DEFAULT_CONFIG = '{"services": [], "sla_days": 10}'

TENANTS = [
    {
        "slug": "demo-riverside",
        "name": "Riverside Municipality",
        "departments": [("water", "Water & Sanitation"), ("roads", "Roads & Transport")],
        "wards": [("central", "Central Ward", "W1"), ("harbour", "Harbour Ward", "W2")],
    },
    {
        "slug": "demo-harbourcity",
        "name": "Harbour City",
        "departments": [("waste", "Waste Management"), ("parks", "Parks & Recreation")],
        "wards": [("north", "North Ward", "N1"), ("old-town", "Old Town Ward", "O1")],
    },
]


async def seed(settings: Settings | None = None) -> list[uuid.UUID]:
    settings = settings or Settings()
    # The tenant app role has no write grant on platform tables: seeding
    # REQUIRES a platform/migration connection — never fall back.
    url = os.getenv("MIGRATION_DATABASE_URL") or os.getenv("PLATFORM_DATABASE_URL")
    if not url:
        raise RuntimeError(
            "seed_demo requires MIGRATION_DATABASE_URL or PLATFORM_DATABASE_URL "
            "(the tenant app role cannot write platform tables)."
        )
    database = Database(Settings(database_url=url))
    database.init()

    seeded: list[uuid.UUID] = []
    try:
        async with database.session_factory() as s:
            for spec in TENANTS:
                tenant_id = (
                    await s.execute(
                        text(
                            "INSERT INTO tenant (slug, name, status) "
                            "VALUES (:slug, :name, 'active') "
                            "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name "
                            "RETURNING id"
                        ),
                        {"slug": cast(str, spec["slug"]), "name": cast(str, spec["name"])},
                    )
                ).scalar_one()
                seeded.append(tenant_id)

                await s.execute(
                    text("SELECT set_config('app.tenant_id', :tid, true)"),
                    {"tid": str(tenant_id)},
                )

                await s.execute(
                    text(
                        "INSERT INTO municipality_config (tenant_id, version, config) "
                        "SELECT :tenant_id, 1, CAST(:config AS jsonb) "
                        "WHERE NOT EXISTS ("
                        "  SELECT 1 FROM municipality_config WHERE tenant_id = :tenant_id"
                        ")",
                    ),
                    {"tenant_id": tenant_id, "config": DEFAULT_CONFIG},
                )

                for slug, name in spec["departments"]:
                    await s.execute(
                        text(
                            "INSERT INTO department (tenant_id, slug, name, active) "
                            "VALUES (:tenant_id, :slug, :name, true) "
                            "ON CONFLICT (tenant_id, slug) DO NOTHING"
                        ),
                        {"tenant_id": tenant_id, "slug": slug, "name": name},
                    )
                for slug, name, code in spec["wards"]:
                    await s.execute(
                        text(
                            "INSERT INTO ward (tenant_id, slug, name, code) "
                            "VALUES (:tenant_id, :slug, :name, :code) "
                            "ON CONFLICT (tenant_id, slug) DO NOTHING"
                        ),
                        {"tenant_id": tenant_id, "slug": slug, "name": name, "code": code},
                    )
            await s.commit()
        logger.info("seeded demo tenants", slugs=[cast(str, t["slug"]) for t in TENANTS])
    finally:
        await database.dispose()
    return seeded


def main() -> None:
    settings = get_settings_check()
    configure_logging(settings)
    ids = asyncio.run(seed(settings))
    for tenant_id in ids:
        print(f"tenant ready: {tenant_id}")


def get_settings_check() -> Settings:
    return Settings()


if __name__ == "__main__":
    main()

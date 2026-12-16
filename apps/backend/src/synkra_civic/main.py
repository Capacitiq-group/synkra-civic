"""Application factory.

Stage 0 foundations: health endpoints, async DB session, structured logging
with correlation IDs, OpenTelemetry instrumentation. Domain routers attach
from Stage 1 (PR-003+) via `include_router` calls below.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from synkra_civic.shared.config import Settings, get_settings
from synkra_civic.shared.db import Database, get_session
from synkra_civic.shared.logging import configure_logging, get_logger
from synkra_civic.shared.middleware import CorrelationIdMiddleware
from synkra_civic.shared.redis_client import create_redis
from synkra_civic.shared.tracing import setup_tracing

logger = get_logger(__name__)

api_router = APIRouter(prefix="/api/v1")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    configure_logging(settings)
    database = Database(settings)
    database.init()
    app.state.database = database
    redis_factory: Callable[[Settings], aioredis.Redis] = app.state.redis_factory
    app.state.redis = redis_factory(settings)
    logger.info(
        "startup",
        environment=settings.environment,
        keycloak_url=settings.keycloak_url,
        realm=settings.keycloak_realm,
    )
    try:
        yield
    finally:
        redis_client: aioredis.Redis = app.state.redis
        await redis_client.aclose()
        try:
            await database.dispose()
        except Exception:  # noqa: BLE001 — teardown must not mask the response
            logger.exception("database disposal failed during shutdown")
        logger.info("shutdown")


def create_app(
    settings: Settings | None = None,
    redis_factory: Callable[[Settings], aioredis.Redis] = create_redis,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Synkra Civic API",
        version="0.1.0",
        description="Multi-tenant municipal service-request platform.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.redis_factory = redis_factory
    app.add_middleware(CorrelationIdMiddleware)
    setup_tracing(app, settings)

    live = APIRouter()
    ready = APIRouter()

    @live.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @ready.get("/health/ready")
    async def health_ready() -> JSONResponse:
        """Readiness: the app can reach its database and Redis right now."""
        checks: dict[str, str] = {}
        database: Database = app.state.database
        try:
            async with database.session_factory() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # noqa: BLE001 — health must never raise
            checks["database"] = f"unavailable: {exc.__class__.__name__}"

        try:
            redis_client: aioredis.Redis = app.state.redis
            await redis_client.ping()
            checks["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            checks["redis"] = f"unavailable: {exc.__class__.__name__}"

        ok = all(v == "ok" for v in checks.values())
        body = {"status": "ok" if ok else "unavailable", "checks": checks}
        return JSONResponse(body, status_code=200 if ok else 503)

    app.include_router(live)
    app.include_router(ready)
    # Per-request DB session dependency for domain routers (Stage 1+).
    app.state.get_db_session = Depends(get_session)
    app.include_router(api_router)
    return app


app = create_app()

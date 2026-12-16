"""Health endpoints: /health/live and /health/ready."""

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from synkra_civic.main import create_app
from synkra_civic.shared.config import Settings


@pytest.mark.anyio
async def test_health_live_needs_no_dependencies() -> None:
    app = create_app()  # lifespan not even run — liveness must not depend on it
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_ready_ok(app_client) -> None:
    response = await app_client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"] == {"database": "ok", "redis": "ok"}


@pytest.mark.anyio
async def test_health_ready_reports_unavailable_dependencies() -> None:
    # Point both dependencies at ports nothing is listening on. The app owns
    # its own Database, so this app is fully independent of the shared one.
    settings = Settings(
        database_url="postgresql+asyncpg://nobody:nobody@127.0.0.1:1/none",
        redis_url="redis://127.0.0.1:1/0",
        _env_file=None,
    )
    app: FastAPI = create_app(settings)
    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["database"].startswith("unavailable:")
    assert body["checks"]["redis"].startswith("unavailable:")

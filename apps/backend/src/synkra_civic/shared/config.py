"""Application settings.

Everything is read from environment variables (12-factor); `.env.example`
documents what a deployment must provide. Secrets never live in the repo.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Database (app connects as the non-superuser app role) ---
    database_url: str = "postgresql+asyncpg://synkra_app:synkra_app@localhost:5432/synkra_civic"

    # --- Cache / queues ---
    redis_url: str = "redis://localhost:6379/0"

    # --- Identity (Keycloak, see docs/decisions/ADR-002) ---
    keycloak_url: str = "http://localhost:8080"
    keycloak_realm: str = "synkra-civic"
    keycloak_client_id: str = "civic-resident"

    # --- Object storage (evidence attachments; MinIO in local dev) ---
    s3_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "civic-evidence"

    # --- Deployment ---
    environment: str = "local"

    # Platform administration connection (tenant table writes; separate from
    # the tenant app role). Falls back to the migration connection in dev.
    platform_database_url: str | None = None

    @property
    def is_local(self) -> bool:
        return self.environment in ("local", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()

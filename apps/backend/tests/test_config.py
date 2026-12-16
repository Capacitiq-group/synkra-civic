"""Settings loading: env variables drive configuration; defaults exist for
local development only."""

from synkra_civic.shared.config import Settings


def test_defaults_are_local_dev() -> None:
    settings = Settings(_env_file=None)
    assert settings.environment == "local"
    assert settings.keycloak_realm == "synkra-civic"
    assert settings.keycloak_client_id == "civic-resident"
    assert settings.s3_bucket == "civic-evidence"
    assert settings.database_url.startswith("postgresql+asyncpg://")
    assert settings.redis_url.startswith("redis://")


def test_env_overrides(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db.example:5432/civic")
    monkeypatch.setenv("REDIS_URL", "redis://cache.example:6379/3")
    monkeypatch.setenv("KEYCLOAK_URL", "https://sso.example")
    monkeypatch.setenv("KEYCLOAK_REALM", "prod-realm")
    monkeypatch.setenv("KEYCLOAK_CLIENT_ID", "civic-staff")
    monkeypatch.setenv("S3_ENDPOINT", "https://objects.example")
    monkeypatch.setenv("S3_BUCKET", "evidence-prod")
    monkeypatch.setenv("ENVIRONMENT", "production")

    settings = Settings(_env_file=None)
    assert settings.database_url == "postgresql+asyncpg://u:p@db.example:5432/civic"
    assert settings.redis_url == "redis://cache.example:6379/3"
    assert settings.keycloak_url == "https://sso.example"
    assert settings.keycloak_realm == "prod-realm"
    assert settings.keycloak_client_id == "civic-staff"
    assert settings.s3_endpoint == "https://objects.example"
    assert settings.s3_bucket == "evidence-prod"
    assert settings.environment == "production"
    assert not settings.is_local

.PHONY: dev test lint backend-test shared-test

# Full local dev stack (Postgres+PostGIS, Redis, Keycloak, MinIO) arrives
# with PR-002; for now `dev` runs the backend API only.
dev:
	uv run --project apps/backend uvicorn synkra_civic.main:app --reload

test: backend-test shared-test

backend-test:
	cd apps/backend && uv run pytest

shared-test:
	cd packages/shared-python && uv run pytest

lint:
	uv run --project apps/backend ruff check apps/backend packages/shared-python

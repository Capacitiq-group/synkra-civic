.PHONY: dev stack test typecheck lint audit backend-test shared-test migrate

# Backend API only (needs DATABASE_URL/REDIS_URL — see .env.example / infra/compose)
dev:
	uv run --project apps/backend uvicorn synkra_civic.main:app --reload

# Full local dev stack: Postgres 16 + PostGIS, Redis, Keycloak, MinIO
stack:
	docker compose -f infra/compose/docker-compose.yml up -d

test: backend-test shared-test

backend-test:
	cd apps/backend && uv run pytest

shared-test:
	cd packages/shared-python && uv run pytest

typecheck:
	cd apps/backend && uv run mypy

lint:
	uv run --project apps/backend ruff check apps/backend packages/shared-python

audit:
	cd apps/backend && uv export --no-dev --no-emit-project --no-hashes --format requirements-txt -o /tmp/req.txt \
		&& uv run --with pip-audit python -m pip_audit -r /tmp/req.txt --disable-pip --no-deps

migrate:
	cd apps/backend && uv run alembic upgrade head

seed:
	cd apps/backend && uv run python -m synkra_civic.seed_demo

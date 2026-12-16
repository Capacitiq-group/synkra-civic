# Synkra Civic — backend

FastAPI service for the Synkra Civic platform (multi-tenant municipal
service-request/case management). Skeleton for PR-001; Stage 0 foundations
(config, DB, health, logging, Alembic) land in PR-002.

Layout:

```
src/synkra_civic/
  modules/    # one package per domain (tenancy, identity, audit, ...)
  shared/     # cross-cutting code (config, db, security, policy)
  main.py     # app entrypoint
  worker.py   # background worker entrypoint
tests/        # pytest suite
migrations/   # Alembic (from PR-002)
```

## Development

```bash
uv sync            # from this directory
uv run pytest
uv run ruff check .
uv run uvicorn synkra_civic.main:app --reload
```

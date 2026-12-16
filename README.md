# Synkra Civic

Multi-tenant municipal service-request platform operated by Synkra on behalf
of municipalities: residents report issues and follow their progress; case
officers, supervisors and department heads triage, investigate and resolve
them under SLA-driven workflows; municipal admins configure departments,
wards and services; Synkra staff operate the platform. Synkra Civic is the
civic product — it is **not** the retired "Synkra Business Utilities"
service this repository once hosted (see
[ADR-001](docs/decisions/ADR-001-repurpose-synkra-civic.md)).

> **Status:** Stage 0/1 build-out (PR-001…PR-006). The tree below is real;
> backend foundations land in PR-002, tenancy/identity/audit in PR-003…005.

## Monorepo map

```
synkra-civic/
├── apps/
│   ├── backend/            # FastAPI service (Python 3.12, async SQLAlchemy, Postgres)
│   │   ├── src/synkra_civic/
│   │   │   ├── modules/    # tenancy, identity, audit, cases, workflow, evidence,
│   │   │   │               # notifications, field, geo, admin, integrations
│   │   │   ├── shared/     # config, db, security, policy, logging
│   │   │   ├── main.py     # API entrypoint
│   │   │   └── worker.py   # background worker entrypoint
│   │   ├── tests/
│   │   └── migrations/     # Alembic
│   ├── web-resident/       # resident web app (report & track issues)
│   ├── web-staff/          # staff web app (queues, dashboards)
│   └── web-admin/          # municipal admin web app (config, users, audit)
├── packages/
│   ├── shared-python/      # kept utilities: imaging, qr, ssrf-safe fetch
│   ├── ui/                 # shared UI components
│   └── api-client/         # generated TS client for the backend API
├── infra/compose/          # local dev stack: Postgres+PostGIS, Redis, Keycloak, MinIO
├── docs/
│   ├── architecture/       # design docs & diagrams
│   ├── decisions/          # ADRs
│   └── clean-room/         # reference register + clean-room rules
├── .github/workflows/      # CI
├── Makefile
├── LICENSE                 # proprietary (placeholder wording)
└── README.md
```

## How to run

Prerequisites: [`uv`](https://docs.astral.sh/uv/) (Python 3.12 is handled by
`uv`), Node 22 for the web apps, Docker for the local infra stack.

```bash
# 1. local infra: Postgres 16 + PostGIS, Redis, Keycloak, MinIO
make stack          # docker compose -f infra/compose/docker-compose.yml up -d

# 2. backend API
make migrate        # alembic upgrade head (reads .env — copy .env.example)
make dev            # uvicorn synkra_civic.main:app --reload

# 3. seed demo tenants (optional)
make seed

# lint + tests for all Python packages
make lint
make test
```

`make dev` runs the API only and expects the stack from `make stack` to be
up (it reads `DATABASE_URL`/`REDIS_URL`, see `.env.example`).

## Ground rules for contributors

1. **Original code only** — nothing copied/adapted from FixMyStreet,
   Ushahidi or any other repository; see [docs/clean-room](docs/clean-room/README.md).
2. **No AGPL dependencies** — allowed licences: MIT, BSD, Apache-2.0,
   PostgreSQL Licence, ISC.
3. **Feature branches + PRs only** — no direct pushes to `main`; every PR
   needs review and approval before merge.
4. **No secrets in the repo** — `.env.example` documents what the
   environment must provide.
5. **Tests are part of the PR** — a PR without passing tests is not done.

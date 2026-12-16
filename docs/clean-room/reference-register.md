# Reference register (clean-room)

No source code may be copied, pasted, vendored or adapted from these (or
any other) projects' repositories — see [README](README.md) and ADR-001.
Public docs/specifications are consulted as references only unless a row
explicitly marks a runtime dependency.

| Reference | Verified licence | Use mode | Decision | Owner | Date |
| --- | --- | --- | --- | --- | --- |
| FixMyStreet (mysociety/fixmystreet) | AGPL-3.0 | Reference only (public docs/specs) | No code reuse; workflow/case concepts studied conceptually only | Synkra Engineering | 2026-12-16 |
| Ushahidi (ushahidi/platform) | AGPL-3.0 | Reference only (public docs) | No code reuse; reporting/triage concepts studied conceptually only | Synkra Engineering | 2026-12-16 |
| Open311 (GeoReport v2 specification) | Open specification (public web docs) | Reference only | Endpoints/payload naming may align with the spec; no implementation copied | Synkra Engineering | 2026-12-16 |
| ODK (Open Data Kit ecosystem) | Apache-2.0 | Reference only | Field-data collection concepts; not a dependency in Stage 0/1 | Synkra Engineering | 2026-12-16 |
| Apache Superset | Apache-2.0 | Reference only | Analytics/dashboards deferred; no embedding decision yet | Synkra Engineering | 2026-12-16 |
| Keycloak | Apache-2.0 | Runtime dependency (identity provider, deployed via infra/compose) | Realm export version-controlled in `infra/keycloak/`; see ADR-002 | Synkra Engineering | 2026-12-16 |

## Dependency licence status (runtime, apps/backend + packages/shared-python)

| Package | Licence | Notes |
| --- | --- | --- |
| fastapi, pydantic, pydantic-settings | MIT | — |
| uvicorn, httpx | BSD-3-Clause | — |
| sqlalchemy, alembic | MIT | — |
| asyncpg | Apache-2.0 | — |
| PyJWT, cryptography | MIT / Apache-2.0 OR BSD-3 | replaced python-jose (unpatched PYSEC advisories) |
| structlog | MIT OR Apache-2.0 | — |
| opentelemetry-* | Apache-2.0 | — |
| redis, qrcode | MIT | — |
| Pillow | MIT-CMU | MIT-family; reviewed and accepted |
| pytest, mypy, ruff, pip-audit, pgserver, fakeredis | MIT / BSD / Apache-2.0 | dev/test only |

AGPL is banned tree-wide (ground rule 2). PyMuPDF was removed on these
grounds in PR-001 (ADR-001).

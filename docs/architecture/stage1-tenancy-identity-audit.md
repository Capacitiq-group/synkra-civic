# Stage 1 architecture: tenancy, identity, audit

Diagrams and notes for the foundations delivered in PR-003…PR-006.

## Tenancy & row-level security

Every tenant-owned table carries `tenant_id` and a `tenant_isolation` RLS
policy bound to the transaction-local `app.tenant_id` setting, which the
application sets with `set_config(..., true)` at the start of each
request transaction. The application role (`synkra_app`) is
NOSUPERUSER/NOBYPASSRLS; the migration role owns the schema and is
separate. Missing or stale context yields zero rows — never another
tenant's data.

```mermaid
flowchart LR
    A[Request] --> B{Resolve tenant\nfrom membership}
    B -- no membership --> C[403]
    B -- membership ok --> D[set_config app.tenant_id\ntransaction-local]
    D --> E[Service query]
    E --> F[(Postgres\nRLS policy: tenant_id =\ncurrent_setting app.tenant_id)]
    F -- other tenant row --> G[0 rows / 404]
    F -- own tenant row --> H[Result]
```

Platform data (the `tenant` table itself) is read-only for the app role;
writes happen only via the platform connection used by provisioning.

## Identity, roles and scopes

Keycloak answers *who you are* (JWT via realm JWKS); the Civic database
answers *what you may do* (memberships, role assignments, scopes).
Interim exception: platform staff authority (`synkra_super_admin`) comes
from a Keycloak realm role — see ADR-004 for the accepted risk and plan.

```mermaid
flowchart TB
    subgraph Keycloak
        R[realm synkra-civic\nclients: civic-resident / civic-staff / civic-admin\nOTP-required flow for civic-admin]
        IdPs[Per-tenant OIDC/SAML IdPs\nconfigured at onboarding]
    end
    subgraph "Civic database (app role)"
        U[user: keycloak_subject unique]
        M[tenant_membership]
        A[role_assignment: role, scope_type, scope_id, read_only, expires_at]
    end
    Token[Bearer JWT] --> V[decode against JWKS\naud + iss checks] --> P[provision user row\nidempotent on sub]
    P --> M --> A --> POL[policy.authorize principal, action, resource] --> Decision
```

The 13 roles and their permission sets live in
`apps/backend/src/synkra_civic/shared/rbac.py`; the role-matrix test pins
the table.

## Audit log

Append-only, per-tenant hash chain, transactional with the change.

```mermaid
sequenceDiagram
    participant C as Caller transaction
    participant S as audit service
    participant DB as Postgres
    C->>S: record(actor, action, resource, metadata)
    S->>DB: pg_advisory_xact_lock(audit-chain:<tenant>)
    S->>DB: SELECT last hash for tenant
    S->>S: hash = sha256(prev | tenant | actor | action | resource | meta | ts)
    S->>DB: INSERT (prev_hash, hash) — same transaction
    Note over C,DB: commit or roll back together
    Note over DB: UPDATE/DELETE refused: REVOKE + trigger
```

Platform events (tenant_id NULL: login attempts, provisioning) chain on a
separate `platform` chain and are invisible to tenant sessions.

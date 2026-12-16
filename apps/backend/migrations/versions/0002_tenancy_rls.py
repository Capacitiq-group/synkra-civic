"""tenancy: tenant, municipality_config, department, ward, service_area + RLS

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16

Security model:
- All tenant-owned tables get ROW LEVEL SECURITY with the same policy:
  rows are visible/writable only when `app.tenant_id` (set per transaction
  by the application) matches the row's tenant_id. NULLIF guards against
  the empty string a SET LOCAL leaves behind on reused connections.
- The application connects as role `synkra_app` — NOT superuser, NO
  BYPASSRLS. Missing/invalid context therefore yields zero rows, never
  another tenant's data.
- DDL belongs to the migration role (the role in MIGRATION_DATABASE_URL),
  which is separate from `synkra_app` and is the table owner.
- The `tenant` table itself is platform data: `synkra_app` may read it
  (tenant resolution) but may never insert/update/delete rows.
"""

import os
from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "synkra_app"
LOCAL_ENVIRONMENTS = ("local", "test", "ci")

TENANT_TABLES = ("municipality_config", "department", "ward", "service_area")


def upgrade() -> None:
    # --- roles -------------------------------------------------------------
    # Migrations NEVER create or change passwords: the role and its password
    # are provisioned out-of-band (compose init script locally, deployment
    # secret elsewhere). Upgrading must not clobber an operator-set password.
    environment = os.getenv("ENVIRONMENT", "local")
    role_exists = op.get_bind().execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": APP_ROLE}
    ).scalar()
    if not role_exists:
        if environment in LOCAL_ENVIRONMENTS:
            # Bare LOGIN role (no password): socket/trust auth locally until
            # the password is provisioned; CI bootstraps it in tests.
            op.execute(f"CREATE ROLE {APP_ROLE} LOGIN")
        else:
            raise RuntimeError(
                f"Role {APP_ROLE} does not exist and ENVIRONMENT={environment!r}. "
                "Provision the role and its password out-of-band (deployment "
                "secret or cluster init) before running migrations."
            )
    op.execute(f"ALTER ROLE {APP_ROLE} NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE")

    # --- tenant ------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug text NOT NULL,
            name text NOT NULL,
            status text NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'suspended')),
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_tenant_slug ON tenant (slug)")

    # --- municipality_config ----------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS municipality_config (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenant (id) ON DELETE CASCADE,
            version int NOT NULL,
            config jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, version)
        )
        """
    )

    # --- department --------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS department (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenant (id) ON DELETE CASCADE,
            slug text NOT NULL,
            name text NOT NULL,
            email text,
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, slug)
        )
        """
    )

    # --- ward --------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ward (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenant (id) ON DELETE CASCADE,
            slug text NOT NULL,
            name text NOT NULL,
            code text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, slug)
        )
        """
    )

    # --- service_area ------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS service_area (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenant (id) ON DELETE CASCADE,
            slug text NOT NULL,
            name text NOT NULL,
            description text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, slug)
        )
        """
    )

    # --- row level security on every tenant-owned table ---------------------
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # FORCE: even the (non-superuser) table owner cannot bypass RLS.
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
                USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
                WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            """
        )

    # --- grants: app role (no DDL, no bypass) -------------------------------
    op.execute("GRANT USAGE ON SCHEMA public TO synkra_app")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(TENANT_TABLES)} TO {APP_ROLE}")
    # tenant table: resolution may read, never write.
    op.execute(f"GRANT SELECT ON tenant TO {APP_ROLE}")
    # future tables created by the migration role inherit these grants
    # (applies to whichever role runs the migration — per environment)
    op.execute(
        f"""
        ALTER DEFAULT PRIVILEGES IN SCHEMA public
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}
        """
    )


def downgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("DROP TABLE IF EXISTS tenant")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {APP_ROLE}"
    )
    # keep the role itself (cluster-level, may hold data in other DBs)

"""audit_log: append-only, hash-chained audit trail

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16

Security model:
- Append-only at the database level: UPDATE/DELETE are revoked from the
  app role AND a trigger blocks them for every role, including the table
  owner. Verification reads (and test-time tampering) must explicitly
  disable the trigger.
- Row-level security: tenant sessions see only their own rows. Platform
  events (tenant_id IS NULL — e.g. login attempts before a tenant is
  resolved) are invisible to tenant sessions; they belong to platform
  administration.
- The hash chain is computed per tenant by the application (audit service)
  inside the caller's transaction, serialised by a per-tenant advisory
  transaction lock.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id bigserial PRIMARY KEY,
            -- RESTRICT (not CASCADE): the audit trail must never be
            -- silently erased with its tenant; offboarding archives the
            -- trail first and then removes rows explicitly (documented in
            -- docs/architecture/audit-notes.md).
            tenant_id uuid REFERENCES tenant (id) ON DELETE RESTRICT,
            actor_type text NOT NULL,
            actor_id text NOT NULL,
            action text NOT NULL,
            resource_type text NOT NULL,
            resource_id text,
            metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
            ip inet,
            user_agent text,
            created_at timestamptz NOT NULL DEFAULT now(),
            prev_hash text NOT NULL,
            hash text NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_audit_log_tenant_created "
        "ON audit_log (tenant_id, created_at DESC)"
    )

    # --- append-only enforcement -------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_log_block_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only: % not permitted',
                TG_OP;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_log_append_only
            BEFORE UPDATE OR DELETE ON audit_log
            FOR EACH ROW EXECUTE FUNCTION audit_log_block_mutation()
        """
    )

    # --- chain-head index: serves WHERE tenant_id IS [NOT] DISTINCT FROM ...
    # ORDER BY id DESC LIMIT 1 for both tenant and platform chains ---
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_audit_log_tenant_id_id "
        "ON audit_log (tenant_id, id DESC)"
    )

    # --- row level security -------------------------------------------------
    op.execute("ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_log FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON audit_log
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (
                (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
                OR (
                    -- Platform rows: only a NON-app connection may write them
                    -- (distinct-role gate, ADR-004; actor_scope is belt and
                    -- suspenders set by audit.record).
                    tenant_id IS NULL
                    AND current_user IS DISTINCT FROM 'synkra_app'
                    AND current_setting('app.actor_scope', true) = 'platform'
                )
            )
        """
    )

    # --- grants: insert + read only -----------------------------------------
    op.execute("GRANT SELECT, INSERT ON audit_log TO synkra_app")
    op.execute("GRANT USAGE, SELECT ON SEQUENCE audit_log_id_seq TO synkra_app")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO synkra_app"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit_log_block_mutation()")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON audit_log")
    op.execute("DROP TABLE IF EXISTS audit_log")

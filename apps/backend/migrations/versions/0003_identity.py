"""identity: user, tenant_membership, role_assignment

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16

Design note (documented in docs/architecture with PR-006):
`user`, `tenant_membership` and `role_assignment` are platform identity
tables WITHOUT row-level security. They are the bootstrap data needed
BEFORE any tenant context exists (resolving which tenants a user belongs
to, and which roles grant access). They are protected at the service
layer and by the policy module; tenant-owned business data remains
protected by RLS from migration 0002 and beyond.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- user ---------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "user" (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            keycloak_subject text NOT NULL,
            user_type text NOT NULL
                CHECK (user_type IN ('resident', 'staff', 'synkra')),
            email text,
            display_name text,
            status text NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'suspended', 'deactivated')),
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS ix_user_keycloak_subject ON "user" (keycloak_subject)'
    )

    # --- tenant_membership ---------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_membership (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES "user" (id) ON DELETE CASCADE,
            tenant_id uuid NOT NULL REFERENCES tenant (id) ON DELETE CASCADE,
            status text NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'suspended', 'revoked')),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, tenant_id)
        )
        """
    )

    # --- role_assignment -----------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS role_assignment (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenant (id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES "user" (id) ON DELETE CASCADE,
            role text NOT NULL
                CHECK (role IN (
                    'municipal_admin', 'executive', 'department_head', 'supervisor',
                    'case_officer', 'field_investigator', 'field_supervisor', 'auditor',
                    'contact_centre', 'synkra_super_admin', 'synkra_tech_admin',
                    'synkra_support', 'synkra_commercial'
                )),
            scope_type text NOT NULL
                CHECK (scope_type IN ('tenant', 'department', 'ward', 'case')),
            scope_id uuid,
            read_only boolean NOT NULL DEFAULT false,
            expires_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (scope_id IS NOT NULL OR scope_type = 'tenant')
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_role_assignment_user_tenant "
        "ON role_assignment (user_id, tenant_id)"
    )

    # --- grants ---------------------------------------------------------------
    op.execute('GRANT SELECT, INSERT, UPDATE ON "user" TO synkra_app')
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_membership TO synkra_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON role_assignment TO synkra_app")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS role_assignment")
    op.execute("DROP TABLE IF EXISTS tenant_membership")
    op.execute('DROP TABLE IF EXISTS "user"')

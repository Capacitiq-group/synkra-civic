"""initial empty migration

Revision ID: 0001
Revises:
Create Date: 2026-12-16

Stage 0 baseline: establishes the alembic_version tracking only. All real
schema arrives with Stage 1 (tenancy in PR-003, identity in PR-004, audit
in PR-005).
"""
from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

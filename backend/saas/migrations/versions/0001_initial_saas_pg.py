"""Initial StarCore Cloud PostgreSQL multi-tenant schema + RLS policies.

Revision ID: 0001_initial_saas_pg
Revises:
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from saas.models import Base, TENANT_RLS_TABLES

revision = "0001_initial_saas_pg"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    if bind.dialect.name == "postgresql":
        for table in TENANT_RLS_TABLES:
            op.execute(sa.text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
            op.execute(
                sa.text(
                    f"CREATE POLICY tenant_isolation ON {table} "
                    f"USING (current_setting('app.current_tenant_id', true) IS NULL "
                    f"OR current_setting('app.current_tenant_id', true) = '' "
                    f"OR tenant_id = current_setting('app.current_tenant_id', true))"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)

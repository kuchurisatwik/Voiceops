"""Security hardening: agent_versions.organization_id, audit_logs, and RLS.

- Adds a denormalized organization_id to agent_versions for per-table RLS.
- Adds the append-only audit_logs table.
- Enables PostgreSQL Row-Level Security (FORCE) on tenant-data tables so a query
  missing its organization_id filter fails closed. The RLS policy matches rows
  against the ``app.current_org`` GUC set per transaction by the application.

All RLS / GUC steps are Postgres-only and skipped on other backends (SQLite tests).

Revision ID: 0002_rls_and_audit
Revises: 0001_initial
Create Date: 2026-08-16
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_rls_and_audit"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Tables that carry organization_id and must be RLS-protected.
_TENANT_TABLES = ["agents", "agent_versions"]


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    # 1. Denormalize organization_id onto agent_versions.
    op.add_column("agent_versions", sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.execute(
        "UPDATE agent_versions SET organization_id = "
        "(SELECT organization_id FROM agents WHERE agents.id = agent_versions.agent_id)"
    )
    op.alter_column("agent_versions", "organization_id", nullable=False)
    op.create_index("ix_agent_versions_org", "agent_versions", ["organization_id"])
    op.create_foreign_key(
        "fk_agent_versions_org", "agent_versions", "organizations",
        ["organization_id"], ["id"],
    )

    # 2. Append-only audit_logs table.
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=True),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("source_ip", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_audit_logs_org", "audit_logs", ["organization_id"])
    op.create_index("ix_audit_logs_created", "audit_logs", ["created_at"])

    # 3. Row-Level Security on tenant tables (Postgres only).
    if is_pg:
        for table in _TENANT_TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            # FORCE so the policy applies even to the table owner (the app role).
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"CREATE POLICY tenant_isolation ON {table} "
                "USING (organization_id = current_setting('app.current_org', true)) "
                "WITH CHECK (organization_id = current_setting('app.current_org', true))"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in _TENANT_TABLES:
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.drop_index("ix_audit_logs_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_org", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_constraint("fk_agent_versions_org", "agent_versions", type_="foreignkey")
    op.drop_index("ix_agent_versions_org", table_name="agent_versions")
    op.drop_column("agent_versions", "organization_id")

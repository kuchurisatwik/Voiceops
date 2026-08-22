"""R2: goals + goal_results (goal/outcome tracking).

Tenant-scoped per-agent objectives and their per-call outcomes, so the platform
can measure task completion (PRD acceptance criteria; roadmap R2). Both tables
carry organization_id under the same RLS backstop as other tenant tables.

Revision ID: 0007_goals
Revises: 0006_tools
Create Date: 2026-08-22
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_goals"
down_revision: str | None = "0006_tools"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_TENANT_TABLES = ["goals", "goal_results"]


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.create_table(
        "goals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("agent_id", sa.String(36), sa.ForeignKey("agents.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "agent_id", "name", name="uq_goal_org_agent_name"),
    )
    op.create_index("ix_goals_org", "goals", ["organization_id"])
    op.create_index("ix_goals_agent", "goals", ["agent_id"])

    op.create_table(
        "goal_results",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("goal_id", sa.String(36), sa.ForeignKey("goals.id"), nullable=False),
        sa.Column("call_id", sa.String(36), sa.ForeignKey("calls.id"), nullable=False),
        sa.Column("achieved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("detail_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_goal_results_org", "goal_results", ["organization_id"])
    op.create_index("ix_goal_results_goal", "goal_results", ["goal_id"])
    op.create_index("ix_goal_results_call", "goal_results", ["call_id"])

    if is_pg:
        for table in _NEW_TENANT_TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"CREATE POLICY tenant_isolation ON {table} "
                "USING (organization_id = current_setting('app.current_org', true)) "
                "WITH CHECK (organization_id = current_setting('app.current_org', true))"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in _NEW_TENANT_TABLES:
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    for table in reversed(_NEW_TENANT_TABLES):
        op.drop_table(table)

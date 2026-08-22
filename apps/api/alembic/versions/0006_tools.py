"""R2: tool_definitions + tool_executions (Tool Gateway).

Tenant-scoped tool registry and an append-only execution log. Both carry
organization_id and are placed under the same Row-Level Security backstop as
other tenant tables (05-ai/tool-specification, 07-security).

Revision ID: 0006_tools
Revises: 0005_session_and_language
Create Date: 2026-08-22
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_tools"
down_revision: str | None = "0005_session_and_language"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_TENANT_TABLES = ["tool_definitions", "tool_executions"]


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.create_table(
        "tool_definitions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("input_schema_json", sa.Text(), nullable=True),
        sa.Column("output_schema_json", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("high_risk", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("timeout_ms", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("cost_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("config_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "name", name="uq_tool_org_name"),
    )
    op.create_index("ix_tool_definitions_org", "tool_definitions", ["organization_id"])

    op.create_table(
        "tool_executions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("tool_id", sa.String(36), sa.ForeignKey("tool_definitions.id"), nullable=False),
        sa.Column("call_id", sa.String(36), nullable=True),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("arguments_json", sa.Text(), nullable=True),
        sa.Column("output_json", sa.Text(), nullable=True),
        sa.Column("error", sa.String(255), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("cost_estimate", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tool_executions_org", "tool_executions", ["organization_id"])
    op.create_index("ix_tool_executions_tool", "tool_executions", ["tool_id"])
    op.create_index("ix_tool_executions_call", "tool_executions", ["call_id"])
    op.create_index("ix_tool_executions_idem", "tool_executions", ["idempotency_key"])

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

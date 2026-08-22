"""R3: memories (durable customer/agent memory).

Tenant-scoped persistent facts reused across calls (05-ai/memory-architecture).
Session memory and live task state remain ephemeral (Redis, runtime-side) and are
not stored here.

Revision ID: 0009_memories
Revises: 0008_knowledge
Create Date: 2026-08-22
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_memories"
down_revision: str | None = "0008_knowledge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.create_table(
        "memories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("customers.id"), nullable=True),
        sa.Column("agent_id", sa.String(36), nullable=True),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_memories_org", "memories", ["organization_id"])
    op.create_index("ix_memories_customer", "memories", ["customer_id"])

    if is_pg:
        op.execute("ALTER TABLE memories ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE memories FORCE ROW LEVEL SECURITY")
        op.execute(
            "CREATE POLICY tenant_isolation ON memories "
            "USING (organization_id = current_setting('app.current_org', true)) "
            "WITH CHECK (organization_id = current_setting('app.current_org', true))"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON memories")
        op.execute("ALTER TABLE memories NO FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE memories DISABLE ROW LEVEL SECURITY")
    op.drop_table("memories")

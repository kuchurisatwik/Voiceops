"""Instant demos: demo_sessions table + organizations.is_demo flag.

A demo session is the lifecycle record for one self-serve demo (expiry, contact email,
source IP, failure reason) and the opaque handle the public API exposes. The heavy
resources (agent, knowledge base, documents, chunks) live in the existing tenant tables
under the demo's own organization, which is flagged ``is_demo`` so billing can exclude
it and operators can bulk-clean demos. Both changes are additive; existing rows default
to ``is_demo = false``.

Revision ID: 0013_demo_sessions
Revises: 0012_kb_embed_provider
Create Date: 2026-09-02
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013_demo_sessions"
down_revision: str | None = "0012_kb_embed_provider"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "demo_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        # Nullable: cleared when the demo's organization is purged at expiry / on request.
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("agent_id", sa.String(36), sa.ForeignKey("agents.id"), nullable=True),
        sa.Column("knowledge_base_id", sa.String(36), sa.ForeignKey("knowledge_bases.id"), nullable=True),
        sa.Column("business_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="provisioning"),
        sa.Column("contact_email", sa.String(320), nullable=True),
        sa.Column("source_ip", sa.String(64), nullable=True),
        sa.Column("failure_reason", sa.String(500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_demo_sessions_org", "demo_sessions", ["organization_id"])
    op.create_index("ix_demo_sessions_email", "demo_sessions", ["contact_email"])
    op.create_index("ix_demo_sessions_expires", "demo_sessions", ["expires_at"])
    op.create_index("ix_demo_sessions_created", "demo_sessions", ["created_at"])

    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_column("is_demo")
    op.drop_index("ix_demo_sessions_created", table_name="demo_sessions")
    op.drop_index("ix_demo_sessions_expires", table_name="demo_sessions")
    op.drop_index("ix_demo_sessions_email", table_name="demo_sessions")
    op.drop_index("ix_demo_sessions_org", table_name="demo_sessions")
    op.drop_table("demo_sessions")

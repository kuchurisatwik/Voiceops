"""Agent workflow definitions: ``agent_versions.workflow_json``.

An agent version may carry an optional conversation workflow (goal, required and
optional slots, offered services, escalation policy) that the runtime's conversation
engine drives. ``rules_json`` already holds the tool + knowledge-base selection, so
the workflow gets its own nullable column instead of being folded into it. Additive;
existing versions read as "no workflow" (NULL).

Revision ID: 0015_agent_workflow
Revises: 0014_appointments
Create Date: 2026-09-05
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015_agent_workflow"
down_revision: str | None = "0014_appointments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_versions") as batch_op:
        batch_op.add_column(sa.Column("workflow_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_versions") as batch_op:
        batch_op.drop_column("workflow_json")

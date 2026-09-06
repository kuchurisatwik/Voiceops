"""Add category column to documents table.

Stores the content type (hours, services, pricing, insurance, policies, staff,
location, emergency, faq, or NULL for uncategorised) so the Knowledge screen
can group documents by type and the agent config UI can show category pills.
Nullable — existing rows default to NULL (uncategorised). No data migration needed.

Revision ID: 0011_document_category
Revises: 0010_billing
Create Date: 2026-08-30
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011_document_category"
down_revision: str | None = "0010_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(sa.Column("category", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_column("category")

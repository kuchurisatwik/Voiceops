"""Add embed_provider and embed_dim columns to knowledge_bases table.

Records which embedding provider (and vector dimension) embedded this knowledge
base's chunks, so retrieval can rebuild the identical provider and produce a query
vector that matches the stored chunk vectors — regardless of the ambient
VOICEOPS_EMBED_PROVIDER setting. Both columns are nullable so legacy knowledge
bases (embedded before this change) fall back to the default embedding provider.
No data migration needed.

Revision ID: 0012_kb_embed_provider
Revises: 0011_document_category
Create Date: 2026-08-31
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_kb_embed_provider"
down_revision: str | None = "0011_document_category"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.add_column(sa.Column("embed_provider", sa.String(32), nullable=True))
        batch_op.add_column(sa.Column("embed_dim", sa.Integer, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.drop_column("embed_dim")
        batch_op.drop_column("embed_provider")

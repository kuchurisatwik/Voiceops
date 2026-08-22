"""R1: session_id + language on calls, session_id on call_events.

Adds correlation by session (runtime live-session id) and the detected/selected
call language (ADR-0001) so operators can inspect the fine-grained lifecycle
timeline. All columns are nullable and additive; no data migration needed.

Revision ID: 0005_session_and_language
Revises: 0004_provider_configs
Create Date: 2026-08-22
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_session_and_language"
down_revision: str | None = "0004_provider_configs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("calls", sa.Column("session_id", sa.String(36), nullable=True))
    op.add_column("calls", sa.Column("language", sa.String(16), nullable=True))
    op.add_column("call_events", sa.Column("session_id", sa.String(36), nullable=True))
    op.create_index("ix_call_events_session", "call_events", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_call_events_session", table_name="call_events")
    op.drop_column("call_events", "session_id")
    op.drop_column("calls", "language")
    op.drop_column("calls", "session_id")

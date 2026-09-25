"""Widen call ids to what the runtime actually sends.

A call's id is the LiveKit room name ("voiceops-demo-<uuid>-<suffix>", 57 characters on the dev
database), but ``calls.id`` and every ``call_id`` column were created as VARCHAR(36), the size of a
UUID. SQLite does not enforce the length, so nothing failed locally; on Postgres the first event
of every real call would have been refused, and with it the transcript, the tool audit and the
callback request. Widening a VARCHAR on Postgres is a catalogue change (no table rewrite), and
the RLS policies only reference ``organization_id``, so none has to be dropped.

SQLite: nothing to do (lengths are not enforced, and batch-altering the ``calls`` primary key
would rebuild every table that references it).

Revision ID: 0017_call_id_width
Revises: 0016_requests
Create Date: 2026-09-25
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_call_id_width"
down_revision: str | None = "0016_requests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WIDE, _NARROW = 128, 36
# (table, column) for the call's own id and every column that stores one.
_COLUMNS = (
    ("calls", "id"),
    ("call_events", "call_id"),
    ("transcripts", "call_id"),
    ("recordings", "call_id"),
    ("goal_results", "call_id"),
    ("usage_events", "call_id"),
    ("tool_executions", "call_id"),
    ("requests", "call_id"),
    ("appointments", "call_id"),
)


def _resize(length: int, previous: int) -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table, column in _COLUMNS:
        op.alter_column(table, column, type_=sa.String(length), existing_type=sa.String(previous))


def upgrade() -> None:
    _resize(_WIDE, _NARROW)


def downgrade() -> None:
    # Fails, as it should, while any stored call id is longer than 36 characters.
    _resize(_NARROW, _WIDE)

"""Real bookings: the tenant-scoped ``appointments`` table behind the calendar tools.

The calendar tool handlers (book / reschedule / cancel / availability) used to be
pure mocks; they now persist and read appointments so a slot booked on one call is
unavailable on the next. ``booking_id`` is the short speakable id read out to the
caller and is unique per organization. ``call_id`` is informational (no FK: tool
dry-runs have no call, and the call row can arrive after the tool ran). On Postgres
the table sits under the same Row-Level Security backstop as every tenant table.

Revision ID: 0014_appointments
Revises: 0013_demo_sessions
Create Date: 2026-09-05
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014_appointments"
down_revision: str | None = "0013_demo_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "appointments"


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("call_id", sa.String(36), nullable=True),
        sa.Column("booking_id", sa.String(32), nullable=False),
        sa.Column("date", sa.String(32), nullable=False),
        sa.Column("slot", sa.String(32), nullable=False),
        sa.Column("service", sa.String(200), nullable=True),
        sa.Column("patient_name", sa.String(200), nullable=True),
        sa.Column("patient_phone", sa.String(32), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="booked"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "booking_id", name="uq_appointment_org_booking"),
    )
    op.create_index("ix_appointments_org", _TABLE, ["organization_id"])
    op.create_index("ix_appointments_call", _TABLE, ["call_id"])
    op.create_index("ix_appointments_date", _TABLE, ["date"])
    op.create_index("ix_appointments_created", _TABLE, ["created_at"])
    # The availability check always filters on (org, date): give it a covering index.
    op.create_index("ix_appointments_org_date", _TABLE, ["organization_id", "date"])

    if is_pg:
        op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {_TABLE} "
            "USING (organization_id = current_setting('app.current_org', true)) "
            "WITH CHECK (organization_id = current_setting('app.current_org', true))"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {_TABLE}")
        op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_appointments_org_date", table_name=_TABLE)
    op.drop_index("ix_appointments_created", table_name=_TABLE)
    op.drop_index("ix_appointments_date", table_name=_TABLE)
    op.drop_index("ix_appointments_call", table_name=_TABLE)
    op.drop_index("ix_appointments_org", table_name=_TABLE)
    op.drop_table(_TABLE)

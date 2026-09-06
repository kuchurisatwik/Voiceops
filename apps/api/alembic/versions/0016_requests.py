"""What callers asked for: the tenant-scoped ``requests`` table behind the ``record`` tool.

A job (order, ticket, lead, callback) needs somewhere to put what it collected. Integrating a
tenant's own system through a webhook is the eventual answer, but a business must be able to
answer calls on day one, before anyone has written an endpoint. The ``record`` tool writes here
instead, the agent reads the reference number back, and the console lists them; a job can be
pointed at a webhook later without changing anything the caller hears.

``reference`` is the short, speakable id read out on the call and is unique per organization.
``call_id`` is informational (no FK: tool dry-runs have no call, and the call row can arrive after
the tool ran). On Postgres the table sits under the same Row-Level Security backstop as every
tenant table.

Revision ID: 0016_requests
Revises: 0015_agent_workflow
Create Date: 2026-09-06
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_requests"
down_revision: str | None = "0015_agent_workflow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "requests"


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("call_id", sa.String(36), nullable=True),
        sa.Column("agent_id", sa.String(36), nullable=True),
        sa.Column("reference", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False, server_default="request"),
        sa.Column("summary", sa.String(300), nullable=True),
        sa.Column("contact", sa.String(64), nullable=True),
        sa.Column("details_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(32), nullable=False, server_default="new"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "reference", name="uq_request_org_reference"),
    )
    op.create_index("ix_requests_org", _TABLE, ["organization_id"])
    op.create_index("ix_requests_call", _TABLE, ["call_id"])
    op.create_index("ix_requests_created", _TABLE, ["created_at"])
    # The console lists newest-first per tenant, usually filtered by status.
    op.create_index("ix_requests_org_status", _TABLE, ["organization_id", "status"])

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
    op.drop_index("ix_requests_org_status", table_name=_TABLE)
    op.drop_index("ix_requests_created", table_name=_TABLE)
    op.drop_index("ix_requests_call", table_name=_TABLE)
    op.drop_index("ix_requests_org", table_name=_TABLE)
    op.drop_table(_TABLE)

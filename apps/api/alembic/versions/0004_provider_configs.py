"""R0: provider_configs — pricing as configuration (ADR-0005).

Adds the table that stores INR provider rates as data, not code constants.
A row with organization_id IS NULL is a platform default visible to every
tenant; a row with an organization_id is a per-tenant negotiated override.

RLS (Postgres) therefore differs from the standard tenant_isolation policy: a
tenant may read platform defaults (NULL org) plus its own rows, but may only
write rows for its own org. Platform defaults are managed by the owner/migration
role (RLS not enforced for the owner), not by tenants.

Revision ID: 0004_provider_configs
Revises: 0003_calls_and_telephony
Create Date: 2026-08-22
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_provider_configs"
down_revision: str | None = "0003_calls_and_telephony"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.create_table(
        "provider_configs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), nullable=True),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("pricing_json", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_provider_configs_org", "provider_configs", ["organization_id"])
    op.create_index("ix_provider_configs_provider", "provider_configs", ["provider"])

    if is_pg:
        op.execute("ALTER TABLE provider_configs ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE provider_configs FORCE ROW LEVEL SECURITY")
        # Read: platform defaults (NULL org) OR the current tenant's rows.
        op.execute(
            "CREATE POLICY provider_configs_read ON provider_configs FOR SELECT "
            "USING (organization_id IS NULL "
            "OR organization_id = current_setting('app.current_org', true))"
        )
        # Write: a tenant may only insert/update/delete its own rows. Platform
        # defaults (NULL org) are managed by the owner/migration role.
        op.execute(
            "CREATE POLICY provider_configs_write ON provider_configs FOR ALL "
            "USING (organization_id = current_setting('app.current_org', true)) "
            "WITH CHECK (organization_id = current_setting('app.current_org', true))"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS provider_configs_write ON provider_configs")
        op.execute("DROP POLICY IF EXISTS provider_configs_read ON provider_configs")
        op.execute("ALTER TABLE provider_configs NO FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE provider_configs DISABLE ROW LEVEL SECURITY")
    op.drop_table("provider_configs")

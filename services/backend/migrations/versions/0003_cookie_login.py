"""Separate cookie login attempts from legacy Admin handoffs."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute(
        "ALTER TABLE link_codes ADD COLUMN IF NOT EXISTS flow VARCHAR NOT NULL DEFAULT 'admin'"
    )


def downgrade():
    op.drop_column("link_codes", "flow")

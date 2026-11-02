"""Bind automatic extension login to an account and a browser handoff."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    # 0001 bootstraps current metadata on new databases; support both upgrade paths.
    op.execute("ALTER TABLE link_codes ADD COLUMN IF NOT EXISTS account VARCHAR")
    op.execute("ALTER TABLE link_codes ADD COLUMN IF NOT EXISTS handoff_hash VARCHAR")


def downgrade():
    op.drop_column("link_codes", "handoff_hash")
    op.drop_column("link_codes", "account")

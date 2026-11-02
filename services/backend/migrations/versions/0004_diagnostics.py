"""Append-only tenant diagnostics."""

from alembic import op

from catalog_ai.db import DiagnosticEvent

revision = "0004"
down_revision = "0003"


def upgrade():
    # checkfirst also supports fresh installs whose foundation imports current metadata.
    DiagnosticEvent.__table__.create(op.get_bind(), checkfirst=True)
    op.execute("ALTER TABLE diagnostic_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE diagnostic_events FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_isolation ON diagnostic_events
        USING (tenant_id = current_setting('app.tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.tenant_id', true))""")
    op.execute("REVOKE ALL ON diagnostic_events FROM PUBLIC, catalog_app, catalog_worker")
    op.execute("GRANT SELECT, INSERT ON diagnostic_events TO catalog_app, catalog_worker")


def downgrade():
    DiagnosticEvent.__table__.drop(op.get_bind())

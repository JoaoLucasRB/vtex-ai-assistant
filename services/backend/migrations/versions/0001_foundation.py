"""Foundation, tenant policies and durable worker claim."""

from alembic import op

from catalog_ai.db import Base

revision = "0001"
down_revision = None


def upgrade():
    Base.metadata.create_all(op.get_bind())
    for table in ("records", "jobs"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} USING "
            "(tenant_id = current_setting('app.tenant_id', true)) WITH CHECK "
            "(tenant_id = current_setting('app.tenant_id', true))"
        )
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO catalog_app, catalog_worker")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO catalog_app, catalog_worker"
    )
    op.execute("REVOKE ALL ON alembic_version FROM catalog_app, catalog_worker")
    op.execute("""
        CREATE FUNCTION claim_job(worker text) RETURNS TABLE(id text, tenant_id text)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            UPDATE jobs SET state = CASE WHEN results::jsonb->'products' <> '{}'::jsonb
                THEN 'partial' ELSE 'failed' END, lease_until = NULL
            WHERE state = 'running' AND lease_until < now() AND attempts >= 3;
            RETURN QUERY
            WITH candidate AS (
                SELECT j.id FROM jobs j
                WHERE (j.state = 'queued' AND (j.lease_until IS NULL OR j.lease_until <= now()))
                   OR (j.state = 'running' AND j.lease_until < now() AND j.attempts < 3)
                ORDER BY j.created_at FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE jobs j SET state = 'running', lease_owner = worker,
                lease_until = now() + interval '90 seconds', attempts = attempts + 1
            FROM candidate c WHERE j.id = c.id RETURNING j.id::text, j.tenant_id::text;
        END; $$
    """)
    op.execute("REVOKE ALL ON FUNCTION claim_job(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION claim_job(text) TO catalog_worker")


def downgrade():
    op.execute("DROP FUNCTION claim_job(text)")
    Base.metadata.drop_all(op.get_bind())

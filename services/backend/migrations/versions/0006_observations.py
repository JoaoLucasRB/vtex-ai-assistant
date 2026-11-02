"""Private opt-in collection schedules and source observations."""

from alembic import op

from catalog_ai.db import CollectionSchedule, Observation

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS source_access json NOT NULL DEFAULT '{}'"
    )
    for model in (CollectionSchedule, Observation):
        model.__table__.create(op.get_bind(), checkfirst=True)
        table = model.__tablename__
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC, catalog_app, catalog_worker")
        if table == "observations":
            op.execute("GRANT SELECT ON observations TO catalog_app")
            op.execute("GRANT SELECT, INSERT ON observations TO catalog_worker")
        else:
            op.execute("GRANT SELECT, INSERT, UPDATE ON collection_schedules TO catalog_app")
            op.execute("GRANT SELECT, UPDATE ON collection_schedules TO catalog_worker")
        op.execute(
            f"CREATE POLICY private_app ON {table} TO catalog_app USING (tenant_id=current_setting('app.tenant_id',true) AND owner_user_id=NULLIF(current_setting('app.user_id',true),'')) WITH CHECK (tenant_id=current_setting('app.tenant_id',true) AND owner_user_id=NULLIF(current_setting('app.user_id',true),''))"
        )
        op.execute(
            f"CREATE POLICY tenant_worker ON {table} TO catalog_worker USING (tenant_id=current_setting('app.tenant_id',true)) WITH CHECK (tenant_id=current_setting('app.tenant_id',true))"
        )
    op.execute("""CREATE FUNCTION due_collection_accounts() RETURNS TABLE(tenant_id text)
      LANGUAGE sql SECURITY DEFINER SET search_path=public,pg_temp AS $$
      SELECT DISTINCT s.tenant_id FROM collection_schedules s
      WHERE s.enabled AND s.next_at <= now() ORDER BY s.tenant_id LIMIT 100;
      $$""")
    op.execute("REVOKE ALL ON FUNCTION due_collection_accounts() FROM PUBLIC, catalog_app")
    op.execute("GRANT EXECUTE ON FUNCTION due_collection_accounts() TO catalog_worker")
    op.execute("""CREATE FUNCTION collection_product_count() RETURNS bigint
      LANGUAGE sql SECURITY DEFINER SET search_path=public,pg_temp AS $$
      SELECT COALESCE(sum(json_array_length(product_ids)),0)::bigint FROM collection_schedules
      WHERE tenant_id=current_setting('app.tenant_id',true) AND enabled;
      $$""")
    op.execute("REVOKE ALL ON FUNCTION collection_product_count() FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION collection_product_count() TO catalog_app, catalog_worker"
    )
    op.execute("""CREATE OR REPLACE FUNCTION claim_job(worker text) RETURNS TABLE(id text, tenant_id text)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=public,pg_temp AS $$
      BEGIN
        UPDATE jobs SET state=CASE
          WHEN results::jsonb->>'schemaVersion'='2' THEN CASE
            WHEN jsonb_path_exists(results::jsonb, '$.products.*.analyses.* ? (@.status == "completed" || @.status == "partial")') THEN 'partial' ELSE 'failed' END
          WHEN results::jsonb->'products' <> '{}'::jsonb THEN 'partial' ELSE 'failed' END,
          lease_until=NULL WHERE state='running' AND lease_until<now() AND attempts>=3;
        RETURN QUERY WITH candidate AS (
          SELECT j.id FROM jobs j WHERE
            (j.state='queued' AND (j.lease_until IS NULL OR j.lease_until<=now())) OR
            (j.state='running' AND j.lease_until<now() AND j.attempts<3)
          ORDER BY COALESCE((j.results::jsonb->>'backgroundCollection')::boolean,false),j.created_at
          FOR UPDATE SKIP LOCKED LIMIT 1)
        UPDATE jobs j SET state='running',lease_owner=worker,
          lease_until=now()+interval '90 seconds',attempts=j.attempts+1
          FROM candidate c WHERE j.id=c.id RETURNING j.id::text,j.tenant_id::text;
      END; $$""")


def downgrade():
    raise RuntimeError("Private observations require a forward migration")

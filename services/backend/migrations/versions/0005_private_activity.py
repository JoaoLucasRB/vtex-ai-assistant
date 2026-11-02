"""Private activity per verified VTEX user; worker remains tenant-scoped."""

from alembic import op

revision = "0005"
down_revision = "0004"
PRIVATE = "('conversation','review','a2a','write')"


def backfill_ownership(connection):
    connection.exec_driver_sql("""UPDATE jobs j SET owner_user_id=s.user_id FROM sessions s
                  WHERE s.id=j.session_id AND s.tenant_id=j.tenant_id AND j.owner_user_id IS NULL""")
    connection.exec_driver_sql("""UPDATE records SET owner_user_id=data->>'user' WHERE kind='conversation'
                  AND owner_user_id IS NULL AND json_typeof(data->'user')='string' AND length(data->>'user')>0""")
    connection.exec_driver_sql("""UPDATE records r SET owner_user_id=j.owner_user_id FROM jobs j
      WHERE r.tenant_id=j.tenant_id AND r.owner_user_id IS NULL AND
      ((r.kind='conversation' AND r.data->>'auditId'=j.id) OR
       (r.kind='review' AND r.data->>'jobId'=j.id) OR
       (r.kind='a2a' AND r.data->'metadata'->>'auditId'=j.id) OR
       (r.kind='write' AND r.data->>'jobId'=j.id AND r.data->>'actor'=j.owner_user_id))""")


def upgrade():
    for table in ("jobs", "records"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS owner_user_id varchar")
    backfill_ownership(op.get_bind())
    op.execute("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_tenant_id_idempotency_key_key")
    op.execute("ALTER TABLE records DROP CONSTRAINT IF EXISTS records_tenant_id_kind_key_key")
    op.execute("""DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='uq_jobs_owner_idempotency') THEN
       ALTER TABLE jobs ADD CONSTRAINT uq_jobs_owner_idempotency UNIQUE(tenant_id,owner_user_id,idempotency_key);
       END IF; END $$""")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_jobs_owner_time ON jobs(tenant_id,owner_user_id,created_at,id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_records_owner_time ON records(tenant_id,owner_user_id,created_at,id)"
    )
    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS uq_records_shared ON records(tenant_id,kind,key) WHERE kind NOT IN {PRIVATE}"
    )
    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS uq_records_private ON records(tenant_id,owner_user_id,kind,key) WHERE kind IN {PRIVATE}"
    )
    for table in ("jobs", "records"):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"DROP POLICY IF EXISTS private_app ON {table}")
        op.execute(f"DROP POLICY IF EXISTS tenant_worker ON {table}")
        condition = "tenant_id=current_setting('app.tenant_id',true)"
        private = "owner_user_id=NULLIF(current_setting('app.user_id',true),'')"
        if table == "records":
            private = f"(kind NOT IN {PRIVATE} OR ({private}))"
        op.execute(
            f"CREATE POLICY private_app ON {table} TO catalog_app USING ({condition} AND {private}) WITH CHECK ({condition} AND {private})"
        )
        op.execute(
            f"CREATE POLICY tenant_worker ON {table} TO catalog_worker USING ({condition}) WITH CHECK ({condition})"
        )
    op.execute("""CREATE OR REPLACE FUNCTION tenant_has_active_job() RETURNS boolean
      LANGUAGE sql SECURITY DEFINER SET search_path=public,pg_temp AS $$
      SELECT EXISTS(SELECT 1 FROM jobs WHERE tenant_id=current_setting('app.tenant_id',true)
                    AND state IN ('queued','running')) $$""")
    op.execute("REVOKE ALL ON FUNCTION tenant_has_active_job() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION tenant_has_active_job() TO catalog_app")
    op.execute("""CREATE OR REPLACE FUNCTION protect_activity_owner() RETURNS trigger
      LANGUAGE plpgsql SET search_path=public,pg_temp AS $$ BEGIN
      IF current_user='catalog_app' THEN
        IF NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id THEN
          RAISE EXCEPTION 'Activity ownership is immutable' USING ERRCODE='42501';
        END IF;
        IF TG_TABLE_NAME='records' THEN
          IF NEW.kind IS DISTINCT FROM OLD.kind THEN
            RAISE EXCEPTION 'Record kind is immutable' USING ERRCODE='42501';
          END IF;
        END IF;
      END IF;
      RETURN NEW; END $$""")
    op.execute("REVOKE ALL ON FUNCTION protect_activity_owner() FROM PUBLIC")
    for table in ("jobs", "records"):
        op.execute(
            f"CREATE OR REPLACE TRIGGER activity_owner_immutable BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION protect_activity_owner()"
        )


def downgrade():
    raise RuntimeError("Privacy migration is forward-only; restore an isolated backup for rollback")

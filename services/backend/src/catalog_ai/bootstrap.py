import os

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import dict_row


def main():
    url = os.environ["MIGRATION_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with Connection.connect(
        url, autocommit=True, prepare_threshold=0, row_factory=dict_row
    ) as conn:
        PostgresSaver(conn).setup()
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            conn.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            conn.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            conn.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
            conn.execute(
                f"CREATE POLICY tenant_isolation ON {table} USING "
                "(split_part(thread_id, ':', 1) = current_setting('app.tenant_id', true)) "
                "WITH CHECK (split_part(thread_id, ':', 1) = current_setting('app.tenant_id', true))"
            )
            conn.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO catalog_worker")


if __name__ == "__main__":
    main()

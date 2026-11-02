"""Read-only validation after restore; no secrets printed."""

import os

from psycopg import connect

source = os.environ["TEST_OWNER_URL"]
target = os.environ["RESTORE_DATABASE_URL"]
with connect(source) as a, connect(target) as b:
    counts = []
    for table in ("tenants", "sessions", "jobs", "records", "checkpoints"):
        left = a.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        right = b.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        assert left == right, (table, left, right)
        counts.append((table, left))
    b.execute("SET ROLE catalog_app")
    assert b.execute("SELECT count(*) FROM records").fetchone()[0] == 0
print({"restored_tables": len(counts), "rls_without_tenant": "denied"})

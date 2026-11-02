import logging
import os
import subprocess
import time
from pathlib import Path

from cryptography.fernet import Fernet
from psycopg import connect

from catalog_ai.db import now
from catalog_ai.diagnostics import configure_logging, emit


def cleanup_diagnostics(conn):
    conn.execute("DELETE FROM diagnostic_events WHERE created_at < now() - interval '30 days'")


def run():
    url = os.environ["MIGRATION_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with connect(url) as conn:
        cleanup_diagnostics(conn)
        conn.execute("DELETE FROM observations WHERE created_at < now() - interval '90 days'")
        # Observations reference jobs; remove expired source data before job retention.
        conn.execute("DELETE FROM observations o USING jobs j, tenants t WHERE o.job_id=j.id AND j.tenant_id=t.id AND j.created_at < now() - make_interval(days => COALESCE((t.config::jsonb->>'retention_days')::int,90)) AND j.state NOT IN ('queued','running')")
        conn.execute(
            "DELETE FROM records r USING tenants t WHERE r.tenant_id=t.id AND r.created_at < now() - make_interval(days => COALESCE((t.config::jsonb->>'retention_days')::int,90)) AND r.kind IN ('conversation', 'cache', 'snapshot', 'review', 'a2a')"
        )
        conn.execute(
            "DELETE FROM jobs j USING tenants t WHERE j.tenant_id=t.id AND j.created_at < now() - make_interval(days => COALESCE((t.config::jsonb->>'retention_days')::int,90)) AND j.state NOT IN ('queued','running')"
        )
        conn.execute("DELETE FROM nonces WHERE expires_at < now()")
        conn.execute("DELETE FROM link_codes WHERE expires_at < now()")
        conn.execute(
            "UPDATE sessions SET revoked = true, vtex_token = '' WHERE absolute_at < now()"
        )
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            conn.execute(
                f"DELETE FROM {table} WHERE split_part(thread_id, ':', 2) NOT IN (SELECT id FROM jobs)"
            )
        for (tenant,) in conn.execute(
            "SELECT id FROM tenants WHERE config::jsonb ? 'deletion_requested'"
        ).fetchall():
            if conn.execute(
                "SELECT 1 FROM jobs WHERE tenant_id=%s AND state='running' AND lease_until>now()",
                (tenant,),
            ).fetchone():
                continue
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                conn.execute(
                    f"DELETE FROM {table} WHERE split_part(thread_id, ':', 1)=%s", (tenant,)
                )
            conn.execute(
                "DELETE FROM link_codes WHERE session_id IN (SELECT id FROM sessions WHERE tenant_id=%s)",
                (tenant,),
            )
            for table in ("observations", "collection_schedules", "diagnostic_events", "records", "jobs", "sessions"):
                conn.execute(f"DELETE FROM {table} WHERE tenant_id=%s", (tenant,))
            conn.execute("DELETE FROM tenants WHERE id=%s", (tenant,))
    backup = subprocess.run(
        [os.environ.get("PG_DUMP_BIN", "pg_dump"), "--dbname", url, "--format=custom"],
        check=True,
        capture_output=True,
    )
    directory = Path(os.environ.get("BACKUP_DIRECTORY", "/backups"))
    directory.mkdir(exist_ok=True)
    encrypted = Fernet(os.environ["BACKUP_KEY"].encode()).encrypt(backup.stdout)
    (directory / (now().strftime("%Y%m%d") + ".dump.fernet")).write_bytes(encrypted)
    for stale in sorted(directory.glob("*.dump.fernet"))[:-7]:
        stale.unlink()
    emit("maintenance_finished", stage="maintenance")


if __name__ == "__main__":
    configure_logging("maintenance")
    emit("startup", stage="maintenance")
    while True:
        try:
            run()
        except Exception:
            logging.getLogger("catalog_ai.maintenance").error("", exc_info=True)
            raise SystemExit(1) from None
        time.sleep(86400)

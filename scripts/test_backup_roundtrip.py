"""Exercise backup + restore against isolated local test DB only."""

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from catalog_ai.maintenance import run
from dotenv import load_dotenv
from psycopg import connect

root = Path(__file__).resolve().parents[1]
load_dotenv(root / ".env")
owner = os.environ["TEST_OWNER_URL"]
if urlparse(owner).hostname not in ("localhost", "127.0.0.1") or not urlparse(
    owner
).path.endswith("_test"):
    raise SystemExit("Requires isolated local _test database")
base = root / ".tools/postgres/node_modules/@embedded-postgres/windows-x64/native/bin"
os.environ.update(
    MIGRATION_DATABASE_URL=owner,
    BACKUP_DIRECTORY=str(root / ".tools/test-backups"),
    PG_DUMP_BIN=str(base / "pg_dump.exe"),
    PG_RESTORE_BIN=str(base / "pg_restore.exe"),
)
run()
target = owner + "_restore"
with connect(owner, autocommit=True) as conn:
    if conn.execute(
        "SELECT 1 FROM pg_database WHERE datname='catalog_ai_test_restore'"
    ).fetchone():
        raise SystemExit("Restore target already exists; use a fresh isolated cluster")
    conn.execute("CREATE DATABASE catalog_ai_test_restore")
backup = sorted((root / ".tools/test-backups").glob("*.dump.fernet"))[-1]

subprocess.run(
    [
        sys.executable,
        str(root / "scripts/restore_backup.py"),
        str(backup),
        "--target",
        target,
    ],
    check=True,
)
os.environ["RESTORE_DATABASE_URL"] = target
subprocess.run([sys.executable, str(root / "scripts/verify_backup.py")], check=True)

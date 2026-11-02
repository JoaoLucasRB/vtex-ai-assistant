"""Restore only to a new isolated database ending in _restore."""

import argparse
import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from psycopg import connect

parser = argparse.ArgumentParser()
parser.add_argument("backup", type=Path)
parser.add_argument("--target", required=True)
args = parser.parse_args()
url = urlparse(args.target)
if url.hostname not in ("localhost", "127.0.0.1", "postgres") or not url.path.endswith(
    "_restore"
):
    raise SystemExit("Use um banco isolado, local e terminado em _restore")
with connect(args.target) as conn:
    if conn.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
    ).fetchone()[0]:
        raise SystemExit("O banco de restauração deve estar vazio")
plain = Fernet(os.environ["BACKUP_KEY"].encode()).decrypt(args.backup.read_bytes())
subprocess.run(
    [
        os.environ.get("PG_RESTORE_BIN", "pg_restore"),
        "--no-owner",
        "--dbname",
        args.target,
    ],
    input=plain,
    check=True,
)
print("Restauração concluída; valide integridade e leitura antes de qualquer troca.")

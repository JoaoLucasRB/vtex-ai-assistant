"""Get pg_dump/pg_restore from the official EDB PostgreSQL Windows bundle."""

import urllib.request
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
archive = root / ".tools/postgresql-clients.zip"
url = (
    "https://get.enterprisedb.com/postgresql/postgresql-16.9-1-windows-x64-binaries.zip"
)
if not archive.exists():
    urllib.request.urlretrieve(url, archive)
target = root / ".tools/postgres/node_modules/@embedded-postgres/windows-x64/native/bin"
with zipfile.ZipFile(archive) as bundle:
    for name in bundle.namelist():
        if name.endswith(("/pg_dump.exe", "/pg_restore.exe")):
            (target / Path(name).name).write_bytes(bundle.read(name))
print("PostgreSQL client utilities prepared for isolated backup tests")

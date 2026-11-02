"""Generate local secrets without printing them. Never overwrites .env."""

import base64
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = root / ".env"
if target.exists():
    raise SystemExit(".env já existe; preservado.")
values = {
    key: secrets.token_hex(24)
    for key in (
        "OWNER_DB_PASSWORD",
        "APP_DB_PASSWORD",
        "WORKER_DB_PASSWORD",
        "BRIDGE_SECRET",
    )
}
values.update(
    {
        key: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
        for key in ("CREDENTIAL_KEY", "BACKUP_KEY")
    }
)
values["DATABASE_URL"] = (
    "postgresql+psycopg://catalog_app:"
    + values["APP_DB_PASSWORD"]
    + "@localhost:5432/catalog_ai"
)
lines = []
for line in (root / ".env.example").read_text().splitlines():
    key = line.split("=", 1)[0]
    lines.append(key + "=" + values[key] if key in values else line)
target.write_text("\n".join(lines) + "\n")
print(".env criado. Configure Groq, túnel e credenciais VTEX localmente.")

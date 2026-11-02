"""Initialize isolated integration database; refuses non-loopback hosts."""

import os
from urllib.parse import urlparse

import psycopg
from psycopg import sql

url = os.environ.get(
    "TEST_OWNER_URL", "postgresql://catalog_owner@127.0.0.1:55432/postgres"
)
if urlparse(url).hostname not in ("127.0.0.1", "localhost"):
    raise SystemExit("Only loopback test databases are allowed")
with psycopg.connect(url, autocommit=True) as conn:
    for role in ("catalog_app", "catalog_worker"):
        if not conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)
        ).fetchone():
            conn.execute(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOBYPASSRLS")
    for role, variable in (
        ("catalog_app", "TEST_APP_PASSWORD"),
        ("catalog_worker", "TEST_WORKER_PASSWORD"),
    ):
        password = os.environ.get(variable)
        if password:
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )
    if not conn.execute(
        "SELECT 1 FROM pg_database WHERE datname='catalog_ai_test'"
    ).fetchone():
        conn.execute("CREATE DATABASE catalog_ai_test")
print("Isolated PostgreSQL test database ready")

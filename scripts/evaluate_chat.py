"""Explicit live smoke test. Sends only synthetic text, never stored conversations/catalog."""

import argparse
import asyncio
import json
import logging
from urllib.parse import urlparse
from uuid import uuid4

from catalog_ai import chat_ai
from catalog_ai.config import settings
from catalog_ai.db import Tenant, database

CASES = [
    ("Audit product 123.", "audit", ["123"], "en"),
    ("Pode analisar os produtos 123 e 456?", "audit", ["123", "456"], "pt"),
    ("Has my latest audit finished?", "status", [], "en"),
    ("How do I audit a product?", "help", [], "en"),
    ("Como estão as vendas do produto 123?", "unsupported", [], "pt"),
    ("Explain the category warning in my latest audit.", "explain", [], "en"),
]


async def run():
    target = urlparse(
        settings().database_url.replace("postgresql+psycopg://", "postgresql://")
    )
    if (
        target.hostname not in ("127.0.0.1", "localhost")
        or target.path != "/catalog_ai_test"
    ):
        raise SystemExit("Requires an isolated loopback catalog_ai_test DATABASE_URL")
    if not settings().groq_api_key:
        raise SystemExit("Configure GROQ_API_KEY locally")
    tenant = "chat-eval-" + str(uuid4())[:8]
    with database() as db:
        db.add(Tenant(id=tenant, config={}))
    results = []
    for index, (message, expected, products, lang) in enumerate(CASES):
        try:
            result = await chat_ai.interpret(tenant, message, [], {})
            results.append(
                {
                    "case": index + 1,
                    "passed": result.kind == expected
                    and result.product_ids == products
                    and result.language == lang,
                    "kind": result.kind,
                    "product_ids": result.product_ids,
                    "reference": result.reference,
                    "language": result.language,
                }
            )
        except Exception as error:
            results.append(
                {
                    "case": index + 1,
                    "passed": False,
                    "error_class": type(error).__name__,
                    "http_status": getattr(error, "status_code", None),
                }
            )
    print(json.dumps({"synthetic_only": True, "results": results}))
    return 0 if all(case["passed"] for case in results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    logging.disable(logging.CRITICAL)
    raise SystemExit(asyncio.run(run()))

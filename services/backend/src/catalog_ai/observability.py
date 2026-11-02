import hashlib
import os
from uuid import uuid4

from langsmith import Client

from catalog_ai.config import settings
from catalog_ai.db import now


def audit_metric(tenant: str, *, tokens: int, findings: int, partial: bool) -> None:
    if not settings().langsmith_tracing or not os.environ.get("LANGSMITH_API_KEY"):
        return
    # Never pass prompts, product values, chat, credentials or raw tool results.
    try:
        Client().create_run(
            id=uuid4(),
            name="catalog-audit-metrics",
            run_type="chain",
            inputs={"operation": "audit_product"},
            outputs={"tokens": tokens, "finding_count": findings, "partial": partial},
            start_time=now(),
            end_time=now(),
            extra={"metadata": {"tenant_hash": hashlib.sha256(tenant.encode()).hexdigest()[:16]}},
        )
    except Exception:
        pass  # Observability availability must not alter audit outcome.

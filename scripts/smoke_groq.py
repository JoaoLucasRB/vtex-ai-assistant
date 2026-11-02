"""One synthetic product, no customer data and no secret output."""

import asyncio

from catalog_ai.ai import analyze
from catalog_ai.domain import Product
from langsmith import tracing_context


async def main():
    with tracing_context(enabled=False):
        try:
            result = await analyze(
                Product(
                    id="1",
                    name="Suco de uva 500 ml",
                    description="Suco de uva. Embalagem de 300 ml.",
                    specifications={"volume": "500 ml"},
                )
            )
            print(
                {
                    "partial": result["partial"],
                    "findings": len(result["findings"]),
                    "tokens": result["tokens"],
                    "reason": result.get("reason"),
                }
            )
        except Exception as exc:
            body = getattr(exc, "body", {}) or {}
            detail = body.get("error", body) if isinstance(body, dict) else {}
            print(
                {
                    "error_type": type(exc).__name__,
                    "status": getattr(exc, "status_code", None),
                    "reason": detail.get("message", "")[:1000],
                }
            )
            raise SystemExit(1) from None


asyncio.run(main())

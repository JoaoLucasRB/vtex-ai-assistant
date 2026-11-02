from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from catalog_ai.analyses import TYPES, AnalysisResult, Parameters, aggregate, result
from catalog_ai.analysis_sources import NativeSources, public_get
from catalog_ai.domain import Product


def test_typed_payload_rejects_arbitrary_metrics_and_mismatched_discriminator():
    with pytest.raises(ValidationError):
        result("completed", {"type": "sales_performance", "inventedMetric": 1})
    with pytest.raises(ValidationError):
        Parameters(postalCode="cookie-secret")
    assert len(TYPES) == 12


def test_zero_is_not_unavailable_and_failed_modules_never_approve():
    zero = result("completed", {"type": "inventory_availability", "balances": []})
    missing = result("unavailable", reason="source_not_available")
    assert zero["data"] is not None and missing["data"] is None
    assert aggregate({"1": {"analyses": {"a": zero, "b": missing}}}) == "partial"
    assert aggregate({"1": {"analyses": {"b": missing}}}) == "failed"
    AnalysisResult.model_validate(zero)


@pytest.mark.parametrize(
    "status,expected",
    [(401, "denied"), (403, "denied"), (404, "unavailable"), (429, "failed"), (503, "failed")],
)
async def test_native_source_failure_is_sanitized_and_never_promoted(status, expected):
    source = NativeSources("hibrido", "synthetic-secret", Parameters())
    request = httpx.Request("GET", "https://hibrido.vtexcommercestable.com.br/")
    source.read = AsyncMock(
        side_effect=httpx.HTTPStatusError(
            "synthetic-secret catalog text",
            request=request,
            response=httpx.Response(status, request=request),
        )
    )
    answer = await source.collect("inventory_availability", Product(id="539", skus=[{"id": "1"}]))
    assert answer["status"] == expected
    assert "synthetic-secret" not in str(answer)
    assert source.catalog.user_token == "synthetic-secret"


async def test_conversion_is_unavailable_and_delivery_needs_context():
    source = NativeSources("hibrido", "synthetic", Parameters())
    source.read = AsyncMock()
    assert (await source.collect("conversion_funnel", Product(id="539")))["status"] == "unavailable"
    assert (await source.collect("delivery_eligibility", Product(id="539")))[
        "reasonCode"
    ] == "postal_code_required"
    source.read.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        "http://hibrido.myvtex.com/",
        "https://127.0.0.1/",
        "https://hibrido.myvtex.com.evil.test/",
        "https://secret@hibrido.myvtex.com/",
        "https://hibrido.myvtex.com:8000/",
    ],
)
async def test_public_sources_reject_untrusted_urls(url):
    with pytest.raises(ValueError):
        await public_get(url, {"hibrido.myvtex.com"})


async def test_inventory_uses_actual_zero_and_warehouse_values():
    source = NativeSources("hibrido", "synthetic", Parameters())
    source.read = AsyncMock(
        return_value={"balance": [{"warehouseId": "A", "totalQuantity": 0, "reservedQuantity": 0, "hasUnlimitedQuantity": False}]}
    )
    answer = await source.collect("inventory_availability", Product(id="539", skus=[{"id": "42"}]))
    assert answer["data"]["balances"][0]["total"] == 0
    assert answer["issues"][0]["rule"] == "inventory_availability.no_unreserved_stock"
    assert answer["issues"][0]["reviewable"] is False
    assert '"total": 0' in answer["issues"][0]["evidence"][0]["value"]


async def test_sales_aggregates_only_merchandise_and_separates_currency_channel_seller():
    from datetime import datetime, timezone

    source = NativeSources("hibrido", "synthetic", Parameters())
    stamp = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    from datetime import timedelta

    order = {
        "creationDate": (stamp - timedelta(days=2)).isoformat(),
        "status": "invoiced",
        "salesChannel": "1",
        "clientProfileData": {"email": "private@synthetic.test"},
        "storePreferencesData": {"currencyCode": "BRL"},
        "items": [{"id": "42", "quantity": 2, "sellingPrice": 1250, "seller": "1"}],
    }
    source.read = AsyncMock(
        side_effect=[{"paging": {"total": 1}, "list": [{"orderId": "order-1"}]}, order]
    )
    answer = await source.collect("sales_performance", Product(id="539", skus=[{"id": "42"}]))
    assert answer["data"]["buckets"][0]["revenueMinor"] == 2500
    assert answer["data"]["buckets"][0]["units"] == 2
    assert "private@synthetic.test" not in str(answer)


async def test_native_feedback_uses_verified_rating_distribution_only():
    source = NativeSources("hibrido", "synthetic", Parameters())
    source.read = AsyncMock(
        return_value={
            "average": 5,
            "totalCount": 2,
            "starsFive": 2,
            "starsFour": 0,
            "starsThree": 0,
            "starsTwo": 0,
            "starsOne": 0,
        }
    )
    answer = await source.collect("customer_feedback", Product(id="539"))
    assert answer["data"]["distribution"]["5"] == 2
    assert answer["status"] == "partial"


async def test_synthetic_browser_blocks_mutations_and_private_targets(monkeypatch):
    import asyncio
    import sys
    from urllib.parse import urlsplit

    from catalog_ai.page_inspection import inspect_page

    seen = []
    html = b'<html><head><meta name="viewport" content="width=device-width"></head><body><h1>Synthetic</h1><select><option>A</option></select><div style="width:900px">wide</div><a href="https://hibrido.myvtex.com/missing">link</a><script>fetch("http://127.0.0.1/private");fetch("/mutate",{method:"POST"});</script></body></html>'

    async def public(url, hosts):
        if urlsplit(url).hostname not in hosts:
            raise ValueError("blocked")
        seen.append(url)
        return (404, b"missing") if url.endswith("/missing") else (200, html)

    monkeypatch.setattr("catalog_ai.analysis_sources.public_get", public)

    def run():
        factory = asyncio.ProactorEventLoop if sys.platform == "win32" else asyncio.new_event_loop
        with asyncio.Runner(loop_factory=factory) as runner:
            return runner.run(
                inspect_page("https://hibrido.myvtex.com/test/p", {"hibrido.myvtex.com"})
            )

    answer = await asyncio.to_thread(run)
    assert answer["rendered"] is True and answer["mobileHorizontalOverflow"] is True
    assert answer["variationControls"] == 1 and answer["brokenLinks"] == 1
    assert all("/mutate" not in url and "127.0.0.1" not in url for url in seen)

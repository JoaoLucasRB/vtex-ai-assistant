from unittest.mock import AsyncMock, patch

import pytest

from catalog_ai.integrations import Catalog


@pytest.mark.asyncio
@pytest.mark.parametrize("entries", [[{"Id": 456, "ProductId": 123}], [456]])
async def test_product_loads_skus_from_objects_or_ids(entries):
    async def request(method, route):
        responses = {
            "/api/catalog/pvt/product/123": {"CategoryId": 1, "BrandId": 2},
            "/api/catalog_system/pvt/products/123/specification": [],
            "/api/catalog_system/pvt/sku/stockkeepingunitByProductId/123": entries,
            "/api/catalog/pvt/stockkeepingunit/456": {"Name": "Variação"},
            "/api/catalog/pvt/stockkeepingunit/456/ean": [],
            "/api/catalog/pvt/stockkeepingunit/456/specification": [],
            "/api/catalog/pvt/brand/2": {"Name": "Marca"},
        }
        return responses[route]

    catalog = Catalog("hibrido", "user-token")
    with patch.object(catalog, "request", AsyncMock(side_effect=request)):
        product = await catalog.product("123")
    assert product.skus[0]["id"] == "456"
    assert product.skus[0]["name"] == "Variação"


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", [{}, {"Id": "invalid/path"}, None])
async def test_product_rejects_invalid_sku_ids(entry):
    catalog = Catalog("hibrido", "user-token")
    request = AsyncMock(side_effect=[{"CategoryId": 1, "BrandId": 2}, [], [entry]])
    with patch.object(catalog, "request", request):
        with pytest.raises(ValueError, match="SKU inválido"):
            await catalog.product("123")
    assert request.await_count == 3

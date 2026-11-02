"""Bounded read-only native collectors; user credentials never follow public asset requests."""

import asyncio
import hashlib
import ipaddress
import json
import re
import socket
import struct
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from catalog_ai.analyses import Parameters, result
from catalog_ai.diagnostics import Operation, external_call, provider_id
from catalog_ai.domain import Product
from catalog_ai.integrations import Catalog


class NativeSources:
    def __init__(self, account: str, token: str, parameters: Parameters):
        self.catalog = Catalog(account, token)  # Never integration fallback for new domains.
        self.account = account
        self.parameters = parameters

    async def read(self, route, *, pricing=False, reviews=False, body=None, params=None):
        host = (
            f"https://api.vtex.com/{self.account}"
            if pricing
            else f"https://{self.account}.myvtex.com"
            if reviews
            else f"https://{self.account}.vtexcommercestable.com.br"
        )
        operation: Operation = (
            "pricing_read"
            if pricing
            else "reviews_read"
            if reviews
            else "orders_read"
            if "/oms/" in route
            else "inventory_read"
            if "/logistics/" in route
            else "simulation_read"
            if body is not None
            else "analysis_read"
        )
        async with (
            external_call("vtex", operation) as meta,
            httpx.AsyncClient(timeout=15, follow_redirects=False) as client,
        ):
            async with client.stream(
                "POST" if body is not None else "GET",
                host + route,
                headers=self.catalog.headers(),
                json=body,
                params=params,
            ) as response:
                meta.update(
                    http_status=response.status_code,
                    provider_request_id=provider_id(response.headers.get("x-request-id")),
                )
                response.raise_for_status()
                payload = bytearray()
                async for chunk in response.aiter_bytes():
                    payload.extend(chunk)
                    if len(payload) > 4_000_000:
                        raise ValueError("oversized_source")
                return json.loads(payload)

    async def collect(self, kind: str, product: Product) -> dict:
        for attempt in range(3):
            try:
                from catalog_ai.analysis_checks import inspect

                section = await asyncio.wait_for(self._collect(kind, product), timeout=120)
                return inspect(kind, product.id, section)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                    retry = exc.response.headers.get("retry-after", "0")
                    delay = int(retry) if retry.isdigit() else 0
                    if delay > 10:
                        break  # Don't retry earlier than a long provider deadline.
                    await asyncio.sleep(max(2**attempt, delay))
                    continue
                return self.failure(exc)
            except (httpx.TimeoutException, httpx.NetworkError, TimeoutError) as exc:
                if attempt < 2:
                    await asyncio.sleep(2**attempt)
                    continue
                return self.failure(exc)
            except Exception as exc:
                return self.failure(exc)
        return result("failed", reason="source_rate_limited")

    @staticmethod
    def failure(exc: Exception) -> dict:
        try:
            raise exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            return result(
                "denied" if status in (401, 403) else "unavailable" if status == 404 else "failed",
                reason="source_permission_denied"
                if status in (401, 403)
                else "source_not_available"
                if status == 404
                else "source_http_failure",
            )
        except (httpx.TimeoutException, TimeoutError):
            return result("failed", reason="source_timeout")
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError):
            return result("failed", reason="invalid_or_unreachable_source")
        except Exception:
            return result("failed", reason="source_analysis_failed")

    async def prices(self, product):
        prices = []
        for sku in product.skus[:100]:
            raw = await self.read(f"/pricing/prices/{sku['id']}", pricing=True)
            computed = await self.read(
                f"/pricing/prices/{sku['id']}/computed/{self.parameters.channel}", pricing=True
            )
            prices.append(
                {
                    "skuId": sku["id"],
                    "basePrice": raw.get("basePrice"),
                    "listPrice": raw.get("listPrice"),
                    "costPrice": raw.get("costPrice"),
                    "effectivePrice": computed.get("sellingPrice"),
                    "currency": None,
                    "channel": self.parameters.channel,
                }
            )
        return prices

    async def _collect(self, kind, product):
        if kind == "conversion_funnel":
            return result("unavailable", reason="reporting_source_not_configured")
        if kind == "sales_performance":
            return await self.sales(product)
        if kind in ("pricing_promotions", "profitability"):
            prices = await self.prices(product)
            if not prices:
                return result("unavailable", reason="no_skus")
            if kind == "profitability":
                return result(
                    "partial",
                    {"type": kind, "components": prices},
                    limitations=[
                        "configured_cost_is_not_landed_cost",
                        "fees_taxes_freight_and_realized_margin_unavailable",
                        "currency_not_provided",
                    ],
                )
            return result(
                "partial",
                {"type": kind, "prices": prices},
                limitations=["promotion_conditions_not_fully_simulated", "currency_not_provided"],
            )
        if kind == "inventory_availability":
            balances = []
            for sku in product.skus[:100]:
                raw = await self.read(f"/api/logistics/pvt/inventory/skus/{sku['id']}")
                for balance in raw["balance"]:
                    balances.append(
                        {
                            "skuId": sku["id"],
                            "warehouseId": str(balance["warehouseId"]),
                            "total": balance["totalQuantity"],
                            "reserved": balance["reservedQuantity"],
                            "unlimited": balance.get("hasUnlimitedQuantity"),
                        }
                    )
            return result(
                "partial",
                {"type": kind, "balances": balances},
                limitations=["current_observation_only", "sku_limit_100"],
            )
        if kind == "delivery_eligibility":
            if not self.parameters.postalCode:
                return result("skipped", reason="postal_code_required")
            options = []
            for sku in product.skus[:100]:
                raw = await self.read(
                    "/api/checkout/pub/orderForms/simulation",
                    params={"sc": self.parameters.channel},
                    body={
                        "items": [
                            {
                                "id": sku["id"],
                                "quantity": self.parameters.quantity,
                                "seller": self.parameters.seller,
                            }
                        ],
                        "postalCode": self.parameters.postalCode,
                        "country": self.parameters.country,
                    },
                )
                items = raw.get("items", [])
                available = bool(items and items[0].get("availability") == "available")
                slas = [
                    sla for entry in raw.get("logisticsInfo", []) for sla in entry.get("slas", [])
                ]
                for sla in slas:
                    options.append(
                        {
                            "skuId": sku["id"],
                            "available": available,
                            "service": sla["id"],
                            "priceMinor": sla.get("price"),
                            "estimate": sla.get("shippingEstimate"),
                        }
                    )
                if not slas:
                    options.append(
                        {
                            "skuId": sku["id"],
                            "available": False,
                            "service": "none",
                            "priceMinor": None,
                            "estimate": None,
                        }
                    )
            return result(
                "completed",
                {
                    "type": kind,
                    "channel": self.parameters.channel,
                    "seller": self.parameters.seller,
                    "options": options,
                },
            )
        if kind == "customer_feedback":
            raw = await self.read(f"/reviews-and-ratings/api/rating/{product.id}", reviews=True)
            distribution = {
                str(index): raw[key]
                for index, key in enumerate(
                    ("starsOne", "starsTwo", "starsThree", "starsFour", "starsFive"), 1
                )
            }
            if any(not isinstance(n, int) or n < 0 for n in distribution.values()) or raw[
                "totalCount"
            ] != sum(distribution.values()):
                raise ValueError("invalid_ratings")
            return result(
                "partial",
                {
                    "type": kind,
                    "reviewsObserved": raw["totalCount"],
                    "averageRating": raw["average"] if raw["totalCount"] else None,
                    "distribution": distribution,
                },
                limitations=["rating_distribution_only_no_review_themes_or_return_reasons"],
            )
        if kind in ("product_page", "technical_seo", "images_media"):
            return await self.public_analysis(kind, product)
        return result("unavailable", reason="source_not_available")

    async def sales(self, product):
        zone_name = self.catalog.config.get("timezone", "UTC")
        fallback_timezone = "timezone" not in self.catalog.config
        try:
            zone = ZoneInfo(zone_name)
        except ZoneInfoNotFoundError:
            zone_name, zone = "UTC", ZoneInfo("UTC")
            fallback_timezone = True
        until = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        since, previous = until - timedelta(days=30), until - timedelta(days=60)
        orders, total = [], None
        for page in range(1, 5):
            response = await self.read(
                "/api/oms/pvt/orders",
                params={
                    "page": page,
                    "per_page": 50,
                    "orderBy": "creationDate,desc",
                    "f_creationDate": "creationDate:["
                    + previous.astimezone(timezone.utc)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z")
                    + " TO "
                    + (until - timedelta(microseconds=1))
                    .astimezone(timezone.utc)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z")
                    + "]",
                },
            )
            total = response.get("paging", {}).get("total")
            batch = response["list"]
            orders.extend(batch)
            if len(batch) < 50 or isinstance(total, int) and len(orders) >= total:
                break
        buckets: dict[tuple[str, str, str, int | None], dict] = {}
        skus = {s["id"] for s in product.skus}
        for summary in orders:
            identifier = str(summary["orderId"])
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", identifier):
                raise ValueError("invalid_order_id")
            order = await self.read("/api/oms/pvt/orders/" + identifier)
            stamp = datetime.fromisoformat(order["creationDate"].replace("Z", "+00:00"))
            if not previous <= stamp < until:
                continue
            # Only invoiced merchandise is recognized; pending orders are not sales.
            if order.get("status") not in ("invoiced", "canceled"):
                continue
            channel = str(order.get("salesChannel", ""))
            for item in order.get("items", []):
                if str(item["id"]) not in skus:
                    continue
                currency = order.get("storePreferencesData", {}).get("currencyCode")
                seller = str(item.get("seller", ""))
                if not currency or not channel or not seller:
                    raise ValueError("missing_commerce_context")
                decimals = order.get("storePreferencesData", {}).get("currencyDecimalDigits")
                if decimals is not None and (
                    not isinstance(decimals, int) or not 0 <= decimals <= 4
                ):
                    raise ValueError("invalid_currency_scale")
                key = (currency, channel, seller, decimals)
                bucket = buckets.setdefault(
                    key,
                    {
                        "currency": currency,
                        "currencyDecimals": decimals,
                        "channel": channel,
                        "seller": seller,
                        "units": 0,
                        "revenueMinor": 0,
                        "cancelledUnits": 0,
                        "previousUnits": 0,
                        "previousRevenueMinor": 0,
                    },
                )
                quantity = item["quantity"]
                if order["status"] == "canceled":
                    if stamp >= since:
                        bucket["cancelledUnits"] += quantity
                elif stamp >= since:
                    bucket["units"] += quantity
                    bucket["revenueMinor"] += item["sellingPrice"] * quantity
                else:
                    bucket["previousUnits"] += quantity
                    bucket["previousRevenueMinor"] += item["sellingPrice"] * quantity
        limitations = (
            ["invoiced_merchandise_only_excludes_freight_taxes_returns", "timezone_fallback_utc"]
            if fallback_timezone
            else ["invoiced_merchandise_only_excludes_freight_taxes_returns"]
        )
        if total is None or len(orders) < total:
            limitations.append("order_scan_limit_200_or_unknown_total")
        return result(
            "partial" if len(limitations) > 1 else "completed",
            {
                "type": "sales_performance",
                "since": since.isoformat(),
                "until": until.isoformat(),
                "previousSince": previous.isoformat(),
                "timezone": zone_name,
                "ordersScanned": len(orders),
                "buckets": list(buckets.values()),
            },
            limitations=limitations,
        )

    async def public_analysis(self, kind, product):
        # The platform account hostname is derived server-side, never supplied by a model.
        origin = f"https://{self.account}.myvtex.com"
        if kind == "images_media":
            raw = await self.read(
                "/api/catalog_system/pub/products/search", params={"fq": "productId:" + product.id}
            )
            images = []
            visual_images: list[tuple[bytes, str]] = []
            visual_indices = []
            blocked_images = False
            seen: dict[str, str] = {}
            urls = list(
                dict.fromkeys(
                    i["imageUrl"]
                    for p in raw
                    for sku in p.get("items", [])
                    for i in sku.get("images", [])
                )
            )
            for url in urls[:20]:
                try:
                    status, body = await public_get(
                        url, {f"{self.account}.vteximg.com.br", f"{self.account}.vtexassets.com"}
                    )
                except Exception:
                    blocked_images = True
                    images.append(
                        {
                            "url": url,
                            "httpStatus": None,
                            "width": None,
                            "height": None,
                            "duplicateOf": None,
                        }
                    )
                    continue
                width, height = dimensions(body)
                digest = hashlib.sha256(body).hexdigest()
                images.append(
                    {
                        "url": url,
                        "httpStatus": status,
                        "width": width,
                        "height": height,
                        "duplicateOf": seen.get(digest),
                    }
                )
                if status == 200:
                    seen[digest] = url
                mime = (
                    "image/png"
                    if body.startswith(b"\x89PNG")
                    else "image/jpeg"
                    if body.startswith(b"\xff\xd8")
                    else None
                )
                if status == 200 and mime and len(visual_images) < 3:
                    visual_images.append((body, mime))
                    visual_indices.append(len(images) - 1)
            from catalog_ai.vision import inspect_images

            limitations = ["max_20_images", "visual_issues_are_possible_not_confirmed"]
            try:
                checks, limitation = await inspect_images(self.account, product.name, visual_images)
                checks = [
                    {**check, "imageIndex": visual_indices[check["imageIndex"]]} for check in checks
                ]
                if limitation:
                    limitations.append(limitation)
            except Exception:
                checks = []
                limitations.append("semantic_vision_failed")
            if blocked_images:
                limitations.append("some_assets_blocked_or_unreachable")
            return result(
                "partial",
                {"type": kind, "images": images, "visualChecks": checks},
                limitations=limitations,
            )
        url = origin + "/" + quote(product.slug, safe="-") + "/p"
        status, body = await public_get(url, {f"{self.account}.myvtex.com"})
        rendered = {
            "rendered": False,
            "mobileHorizontalOverflow": None,
            "variationControls": None,
            "linksChecked": 0,
            "brokenLinks": 0,
        }
        limitations = ["account_platform_host_may_differ_from_published_store"]
        if kind == "product_page" and status == 200:
            from catalog_ai.page_inspection import inspect_page

            try:
                inspected = await inspect_page(
                    url,
                    {
                        f"{self.account}.myvtex.com",
                        f"{self.account}.vtexassets.com",
                        f"{self.account}.vteximg.com.br",
                        "io.vtex.com",
                    },
                )
                body = inspected.pop("html").encode()
                rendered = inspected
                limitations.extend(
                    [
                        "bounded_resources_and_first_10_links_only",
                        "variation_controls_observed_without_mutation",
                    ]
                )
            except Exception:
                limitations.append("browser_inspection_unavailable_static_html_only")
        parser = PageParser()
        parser.feed(body.decode("utf-8", errors="replace"))
        if kind == "product_page":
            return result(
                "partial",
                {
                    "type": kind,
                    "url": url,
                    "httpStatus": status,
                    "title": parser.title or None,
                    "productNamePresent": bool(product.name)
                    and product.name.casefold() in parser.text.casefold(),
                    "viewportDeclared": "viewport" in parser.meta,
                    **rendered,
                },
                limitations=limitations,
            )
        return result(
            "partial",
            {
                "type": kind,
                "url": url,
                "httpStatus": status,
                "canonical": parser.canonical,
                "robots": parser.meta.get("robots"),
                "structuredDataBlocks": parser.structured,
                "title": parser.title or None,
                "metaDescription": parser.meta.get("description"),
            },
            limitations=[
                "static_html_only",
                "json_ld_presence_not_semantic_validation",
                "http_x_robots_tag_not_collected",
                "account_platform_host_may_differ_from_published_store",
            ],
        )


async def public_get(url: str, allowed_hosts: set[str]) -> tuple[int, bytes]:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in allowed_hosts
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
    ):
        raise ValueError("unsafe_public_target")
    addresses = await asyncio.get_running_loop().getaddrinfo(
        parsed.hostname, 443, type=socket.SOCK_STREAM
    )
    if not addresses or any(
        not ipaddress.ip_address(address[4][0]).is_global for address in addresses
    ):
        raise ValueError("unsafe_public_address")
    # Pin the verified DNS result while retaining TLS SNI and Host. No credential headers.
    address = addresses[0][4][0]
    pinned = parsed._replace(netloc=f"[{address}]" if ":" in address else address).geturl()
    async with (
        external_call("vtex", "public_asset_read") as meta,
        httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client,
    ):
        async with client.stream(
            "GET",
            pinned,
            headers={"Host": parsed.hostname},
            extensions={"sni_hostname": parsed.hostname},
        ) as response:
            meta.update(
                http_status=response.status_code,
                provider_request_id=provider_id(response.headers.get("x-request-id")),
            )
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 4_000_000:
                    raise ValueError("oversized_public_response")
            if 300 <= response.status_code < 400:
                raise ValueError("redirect_not_allowed")
            return response.status_code, bytes(data)


def dimensions(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if data.startswith(b"\xff\xd8"):
        pos = 2
        while pos + 8 < len(data):
            if data[pos] != 255:
                break
            marker = data[pos + 1]
            size = int.from_bytes(data[pos + 2 : pos + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2) and size >= 7:
                height, width = struct.unpack(">HH", data[pos + 5 : pos + 9])
                return width, height
            if size < 2:
                break
            pos += 2 + size
    return None, None


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.text = ""
        self.in_title = False
        self.meta: dict[str, str] = {}
        self.canonical = None
        self.structured = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and values.get("name"):
            self.meta[values["name"].lower()] = values.get("content") or ""
        if tag == "link" and values.get("rel") == "canonical":
            self.canonical = values.get("href")
        if tag == "script" and values.get("type") == "application/ld+json":
            self.structured += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        self.text += data[:10000]
        if self.in_title:
            self.title += data

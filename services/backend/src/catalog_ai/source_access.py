"""Revalidate native domain access before returning stored sensitive analysis data."""

from datetime import datetime

import httpx
from sqlalchemy import select

from catalog_ai.analyses import Parameters, result
from catalog_ai.analysis_sources import NativeSources
from catalog_ai.db import Observation, Session, database, now
from catalog_ai.security import decrypt


async def filter_report(actor, report: dict, *, fresh=False) -> dict:
    import copy

    output = copy.deepcopy(report)
    sources = NativeSources(actor.tenant_id, decrypt(actor.vtex_token), Parameters())
    for product_id, product in output["results"].get("products", {}).items():
        skus = product.get("snapshot", {}).get("skus", [])
        if not skus:
            continue
        sku = str(skus[0]["id"])
        for kind, section in product.get("analyses", {}).items():
            if not section.get("data"):
                continue
            domain = {
                "sales_performance": "orders",
                "pricing_promotions": "pricing",
                "profitability": "pricing",
                "inventory_availability": "inventory",
            }.get(kind)
            if not domain:
                continue
            with database(actor.tenant_id, actor.user_id) as db:
                current = db.get(Session, actor.id)
                cache = (current.source_access or {}).get(domain)
            if (
                not fresh
                and cache
                and (now() - datetime.fromisoformat(cache["at"])).total_seconds() < 300
            ):
                granted = cache["granted"]
                unavailable = False
            else:
                unavailable = False
                try:
                    if domain == "orders":
                        await sources.read("/api/oms/pvt/orders", params={"page": 1, "per_page": 1})
                    elif domain == "pricing":
                        await sources.read("/pricing/prices/" + sku, pricing=True)
                    else:
                        await sources.read("/api/logistics/pvt/inventory/skus/" + sku)
                    granted = True
                except PermissionError:
                    granted = False
                except httpx.HTTPStatusError as exc:
                    granted = False
                    unavailable = exc.response.status_code not in (401, 403)
                except Exception:
                    granted, unavailable = False, True
                if not unavailable:
                    with database(actor.tenant_id, actor.user_id) as db:
                        current = db.get(Session, actor.id)
                        current.source_access = {
                            **(current.source_access or {}),
                            domain: {"at": now().isoformat(), "granted": granted},
                        }
            if not granted:
                product["analyses"][kind] = result(
                    "failed" if unavailable else "denied",
                    reason="source_access_temporarily_unavailable"
                    if unavailable
                    else "source_access_revalidation_failed",
                )
            elif kind in ("pricing_promotions", "inventory_availability"):
                with database(actor.tenant_id, actor.user_id) as db:
                    query = select(Observation).where(
                        Observation.analysis_type == kind, Observation.product_id == product_id
                    )
                    if kind == "pricing_promotions":
                        prices = section["data"].get("prices", [])
                        if prices:
                            query = query.where(
                                Observation.data["data"]["prices"][0]["channel"].as_string()
                                == prices[0]["channel"]
                            )
                    rows = list(
                        db.scalars(query.order_by(Observation.created_at.desc()).limit(361))
                    )
                    earliest = db.scalar(
                        query.with_only_columns(Observation.created_at)
                        .order_by(Observation.created_at.asc())
                        .limit(1)
                    )
                stamps = sorted(row.created_at for row in rows)
                if stamps:
                    section["history"] = {
                        "firstObservedAt": (earliest or stamps[0]).isoformat(),
                        "lastObservedAt": stamps[-1].isoformat(),
                        "observedPoints": len(stamps),
                        "gapCount": sum(
                            (b - a).total_seconds() > 7 * 3600 for a, b in zip(stamps, stamps[1:])
                        )
                        + int((now() - stamps[-1]).total_seconds() > 7 * 3600),
                        "truncated": len(rows) == 361,
                        "recentSamples": [
                            {"observedAt": row.created_at.isoformat(), "data": row.data["data"]}
                            for row in rows[:12]
                        ],
                    }
    return output

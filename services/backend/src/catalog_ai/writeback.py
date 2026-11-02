from fastapi import HTTPException
from sqlalchemy import select, text

from catalog_ai.config import settings
from catalog_ai.db import Record, database, now, uid
from catalog_ai.integrations import Catalog
from catalog_ai.security import authorize, decrypt
from catalog_ai.services import get_audit, reviews

FIELDS = {
    "name": "Name",
    "description": "Description",
    "seo_title": "Title",
    "meta_description": "MetaTagDescription",
}


async def preview(token: str, job_id: str, finding_id: str) -> dict:
    actor = await authorize(token, "write", sensitive=True)
    report = await get_audit(token, job_id)
    latest = {r["findingId"]: r for r in await reviews(token, job_id)}
    decision = latest.get(finding_id, {})
    if decision.get("decision") not in ("approved", "adjusted"):
        raise HTTPException(409, "Sugestão sem aprovação")
    for product in report["results"].get("products", {}).values():
        finding = next((f for f in product["findings"] if f["id"] == finding_id), None)
        if not finding:
            continue
        field = finding["field"]
        value = decision.get("adjusted") or finding.get("suggestion")
        if field not in FIELDS or not value:
            raise HTTPException(400, "Campo sem escrita suportada ou valor ausente")
        data = {
            "jobId": job_id,
            "findingId": finding_id,
            "productId": finding["product_id"],
            "field": field,
            "before": product["snapshot"][field],
            "after": value,
            "actor": actor.user_id,
            "state": "preview",
            "createdAt": now().isoformat(),
        }
        with database(actor.tenant_id, actor.user_id) as db:
            row = Record(
                id=uid(),
                tenant_id=actor.tenant_id,
                owner_user_id=actor.user_id,
                kind="write",
                key=uid(),
                data=data,
            )
            db.add(row)
            return {"id": row.id, **data}
    raise HTTPException(404, "Apontamento inexistente")


async def apply(token: str, change_id: str, confirmed_value: str) -> dict:
    actor = await authorize(token, "write", sensitive=True)
    if not settings().write_enabled:
        raise HTTPException(403, "Escrita desabilitada no ambiente")
    catalog = Catalog(actor.tenant_id, decrypt(actor.vtex_token))
    resource = catalog.config.get("write_resource", "")
    if not await catalog.permission(actor.user_id, resource):
        raise HTTPException(403, "Permissão nativa de escrita não comprovada")
    # Keep transaction lock across read/check/write; serializes our own requests only.
    with database(actor.tenant_id, actor.user_id) as db:
        row = db.scalar(
            select(Record).where(Record.id == change_id, Record.kind == "write").with_for_update()
        )
        if not row:
            raise HTTPException(404, "Alteração inexistente")
        data = row.data
        if data["actor"] != actor.user_id or confirmed_value != data["after"]:
            raise HTTPException(403, "Confirmação divergente")
        if data["state"] == "applied":
            return data
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": actor.tenant_id + ":product:" + data["productId"]},
        )
        raw = await catalog.raw(data["productId"])
        field = FIELDS[data["field"]]
        # Recovery after an ambiguous timeout or process crash.
        if raw.get(field, "") == data["after"]:
            row.data = {
                **data,
                "state": "applied",
                "recovered": True,
                "appliedAt": now().isoformat(),
            }
            return row.data
        if raw.get(field, "") != data["before"]:
            row.data = {**data, "state": "conflict"}
            return row.data
        raw[field] = data["after"]
        await catalog.request("PUT", "/api/catalog/pvt/product/" + data["productId"], json=raw)
        updated = await catalog.raw(data["productId"])
        row.data = {
            **data,
            "state": "applied" if updated.get(field) == data["after"] else "verification_failed",
            "appliedAt": now().isoformat(),
            "verifiedValue": updated.get(field),
        }
        return row.data

import base64
import csv
import hashlib
import io
import json
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select, text

from catalog_ai.analyses import TYPES, Parameters, availability, initial_results
from catalog_ai.config import settings
from catalog_ai.db import Job, Record, Session, Tenant, database, now, uid
from catalog_ai.diagnostics import emit, scope
from catalog_ai.domain import CategoryProfile
from catalog_ai.integrations import Catalog
from catalog_ai.security import authorize, decrypt


async def start_audit(
    token: str,
    product_ids: list[str],
    key: str,
    analyses: list[str] | None = None,
    parameters: dict | None = None,
) -> dict:
    actor = await authorize(token, "audit", sensitive=True)
    selected = list(
        dict.fromkeys(analyses if analyses is not None else ["catalog_quality", "catalog_seo"])
    )
    if selected == ["complete"]:
        selected = list(TYPES)
    if not selected or any(kind not in TYPES for kind in selected):
        raise HTTPException(400, "Tipo de análise inválido")
    try:
        context = Parameters.model_validate(parameters or {}).model_dump(mode="json")
    except ValueError:
        raise HTTPException(400, "Contexto de análise inválido") from None
    if (
        analyses != ["complete"]
        and "delivery_eligibility" in selected
        and not context["postalCode"]
    ):
        raise HTTPException(400, "Informe o CEP para analisar entrega")
    if not key or len(key) > 128 or not product_ids or len(product_ids) > settings().max_products:
        raise HTTPException(400, "Solicitação fora dos limites")
    if any(not p.isdigit() for p in product_ids):
        raise HTTPException(400, "Identificadores inválidos")
    with database(actor.tenant_id, actor.user_id) as db:
        tenant = db.get(Tenant, actor.tenant_id)
        if len(product_ids) > tenant.config.get("max_products", settings().max_products):
            raise HTTPException(400, "Limite de produtos da conta excedido")
    request_hash = hashlib.sha256(
        json.dumps(
            {
                "products": sorted(set(product_ids)),
                "analyses": sorted(selected),
                "parameters": context,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    with database(actor.tenant_id, actor.user_id) as db:
        # Serialize enqueue per tenant; RLS alone does not protect cross-row invariants.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:tenant))"), {"tenant": actor.tenant_id}
        )
        prior = db.scalar(
            select(Job).where(Job.tenant_id == actor.tenant_id, Job.idempotency_key == key)
        )
        if prior:
            if prior.request_hash != request_hash:
                legacy_hash = hashlib.sha256(
                    json.dumps(sorted(set(product_ids))).encode()
                ).hexdigest()
                if not (
                    prior.results.get("schemaVersion") != "2"
                    and analyses is None
                    and parameters is None
                    and prior.request_hash == legacy_hash
                ):
                    raise HTTPException(
                        409, "Chave de idempotência reutilizada com outra solicitação"
                    )
            return job_data(prior)
        if db.scalar(text("SELECT tenant_has_active_job()")):
            raise HTTPException(409, "Já existe uma auditoria ativa nesta conta")
        job = Job(
            id=uid(),
            tenant_id=actor.tenant_id,
            session_id=actor.id,
            owner_user_id=actor.user_id,
            idempotency_key=key,
            request_hash=request_hash,
            product_ids=list(dict.fromkeys(product_ids)),
            state="queued",
            results=initial_results(
                selected, list(dict.fromkeys(product_ids)), context, analyses == ["complete"]
            ),
            attempts=0,
        )
        db.add(job)
        db.flush()
        result = job_data(job)
    with scope(audit_id=job.id):
        emit("job_enqueued", stage="queue", outcome="queued")
    return result


def job_data(job: Job) -> dict:
    return {
        "id": job.id,
        "account": job.tenant_id,
        "state": job.state,
        "productIds": job.product_ids,
        "productCount": len(job.product_ids),
        "kind": "catalog",
        "requestedAnalyses": job.results.get(
            "requestedAnalyses", ["catalog_quality", "catalog_seo"]
        ),
        "results": job.results,
        "cancelRequested": job.cancel_requested,
        "createdAt": job.created_at.isoformat(),
    }


async def get_audit(token: str, job_id: str, *, fresh_sources: bool = False) -> dict:
    actor = await authorize(token)
    with database(actor.tenant_id, actor.user_id) as db:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(404, "Auditoria não encontrada")
        report = job_data(job)
    if report["results"].get("schemaVersion") == "2":
        from catalog_ai.source_access import filter_report

        report = await filter_report(actor, report, fresh=fresh_sources)
    return report


async def cancel_audit(token: str, job_id: str) -> dict:
    actor = await authorize(token, "audit", sensitive=True)
    with database(actor.tenant_id, actor.user_id) as db:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(404, "Auditoria não encontrada")
        if job.state in ("queued", "running"):
            job.cancel_requested = True
        result = job_data(job)
    with scope(audit_id=job.id):
        emit("job_cancel_requested", stage="queue", outcome="success")
    return result


async def list_audits(
    token: str, cursor: str | None = None, first: int = 20, summary_only: bool = False
) -> dict:
    actor = await authorize(token)
    if first < 1 or first > 100:
        raise HTTPException(400, "Tamanho de página inválido")
    with database(actor.tenant_id, actor.user_id) as db:
        query = (
            select(
                Job.id,
                Job.tenant_id,
                Job.created_at,
                Job.state,
                Job.product_ids,
                Job.results["progress"].as_float().label("progress"),
                Job.results["requestedAnalyses"].label("analyses"),
                Job.results["completeAudit"].as_boolean().label("complete_audit"),
            )
            if summary_only
            else select(Job)
        ).order_by(Job.created_at.desc(), Job.id.desc())
        if cursor:
            try:
                stamp, identifier = json.loads(base64.urlsafe_b64decode(cursor))
                dt = datetime.fromisoformat(stamp)
            except (ValueError, TypeError):
                raise HTTPException(400, "Cursor inválido") from None
            query = query.where(
                (Job.created_at < dt) | ((Job.created_at == dt) & (Job.id < identifier))
            )
        jobs = (
            list(db.execute(query.limit(first + 1)).mappings())
            if summary_only
            else list(db.scalars(query.limit(first + 1)))
        )
        visible = jobs[:first]
        end = (
            base64.urlsafe_b64encode(
                json.dumps([visible[-1].created_at.isoformat(), visible[-1].id]).encode()
            ).decode()
            if visible
            else None
        )
        page: dict = {
            "nodes": [
                {
                    "id": j.id,
                    "account": j.tenant_id,
                    "createdAt": j.created_at.isoformat(),
                    "state": j.state,
                    "productCount": len(j.product_ids),
                    "kind": "catalog",
                    "requestedAnalyses": j.analyses or ["catalog_quality", "catalog_seo"],
                    "completeAudit": bool(j.complete_audit),
                    "progress": j.progress or 0,
                }
                if summary_only
                else job_data(j)
                for j in visible
            ],
            "endCursor": end,
            "hasNextPage": len(jobs) > first,
        }
    if not summary_only:
        from catalog_ai.source_access import filter_report

        page["nodes"] = [
            await filter_report(actor, report)
            if report["results"].get("schemaVersion") == "2"
            else report
            for report in page["nodes"]
        ]
    return page


async def review(
    token: str, job_id: str, finding_id: str, decision: str, adjusted: str | None = None
) -> dict:
    actor = await authorize(token, "review", sensitive=True)
    if decision not in ("approved", "rejected", "adjusted") or (
        decision == "adjusted" and not adjusted
    ):
        raise HTTPException(400, "Decisão inválida")
    report = await get_audit(token, job_id)
    finding = next(
        (
            f
            for p in report["results"].get("products", {}).values()
            for f in p["findings"]
            if f["id"] == finding_id
        ),
        None,
    )
    if not finding:
        raise HTTPException(404, "Apontamento não encontrado")
    with database(actor.tenant_id, actor.user_id) as db:
        row = Record(
            tenant_id=actor.tenant_id,
            owner_user_id=actor.user_id,
            kind="review",
            key=uid(),
            data={
                "jobId": job_id,
                "findingId": finding_id,
                "decision": decision,
                "adjusted": adjusted,
                "actor": actor.user_id,
                "at": now().isoformat(),
            },
        )
        db.add(row)
        return row.data


async def reviews(token: str, job_id: str) -> list[dict]:
    actor = await authorize(token)
    await get_audit(token, job_id)
    with database(actor.tenant_id, actor.user_id) as db:
        return [
            r.data
            for r in db.scalars(
                select(Record).where(Record.kind == "review").order_by(Record.created_at)
            )
            if r.data["jobId"] == job_id
        ]


async def export_audit(token: str, job_id: str, fmt: str) -> str:
    await authorize(token, "review", sensitive=True)
    report = await get_audit(token, job_id, fresh_sources=True)
    if report["results"].get("schemaVersion") == "2":
        if fmt == "json":
            return json.dumps(report["results"], ensure_ascii=False, indent=2)
        if fmt != "csv":
            raise HTTPException(400, "Formato inválido")
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["produto", "analise", "tipo_registro", "status", "dados"])
        for product_id, product in report["results"].get("products", {}).items():
            for kind, section in product.get("analyses", {}).items():
                payload = section.get("data")
                metrics = {k: v for k, v in (payload or {}).items() if k != "findings"}
                writer.writerow(
                    [
                        product_id,
                        kind,
                        "metrics",
                        section["status"],
                        safe_cell(json.dumps(metrics, ensure_ascii=False)),
                    ]
                )
                for finding in (payload or {}).get("findings", []):
                    writer.writerow(
                        [
                            product_id,
                            kind,
                            "finding",
                            section["status"],
                            safe_cell(json.dumps(finding, ensure_ascii=False)),
                        ]
                    )
                for issue in section.get("issues", []):
                    writer.writerow(
                        [
                            product_id,
                            kind,
                            "finding_read_only",
                            section["status"],
                            safe_cell(json.dumps(issue, ensure_ascii=False)),
                        ]
                    )
        return output.getvalue()
    latest = {r["findingId"]: r for r in await reviews(token, job_id)}
    rows = []
    for product in report["results"].get("products", {}).values():
        for finding in product["findings"]:
            decision = latest.get(finding["id"], {})
            if decision.get("decision") in ("approved", "adjusted"):
                rows.append({**finding, "review": decision})
    if fmt == "json":
        return json.dumps(rows, ensure_ascii=False, indent=2)
    if fmt != "csv":
        raise HTTPException(400, "Formato inválido")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["produto", "sku", "campo", "regra", "evidencia", "sugestao", "decisao"])
    for f in rows:
        values = [
            f["product_id"],
            f.get("sku_id"),
            f["field"],
            f["rule"],
            json.dumps(f["evidence"], ensure_ascii=False),
            f["review"].get("adjusted") or f.get("suggestion"),
            f["review"]["decision"],
        ]
        writer.writerow([safe_cell(str(v or "")) for v in values])
    return output.getvalue()


async def analysis_availability(token: str) -> list[dict]:
    await authorize(token, "audit")
    return availability()


def safe_cell(value: str) -> str:
    return (
        "'" + value
        if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))
        else value
    )


async def product(token: str, identifier: str) -> dict:
    actor = await authorize(token)
    value = await Catalog(actor.tenant_id, decrypt(actor.vtex_token)).product(identifier)
    return value.model_dump()


async def configuration(token: str) -> dict:
    actor = await authorize(token)
    with database(actor.tenant_id, actor.user_id) as db:
        tenant = db.get(Tenant, actor.tenant_id)
        profiles = [r.data for r in db.scalars(select(Record).where(Record.kind == "profile"))]
        return {
            "limits": {
                "monthlyTokens": settings().monthly_token_limit,
                "maxProducts": settings().max_products,
            },
            "profiles": profiles,
            "settings": tenant.config if tenant else {},
        }


async def save_profile(token: str, payload: dict) -> dict:
    actor = await authorize(token, "admin", sensitive=True)
    profile = CategoryProfile.model_validate(payload)
    with database(actor.tenant_id, actor.user_id) as db:
        row = db.scalar(
            select(Record).where(Record.kind == "profile", Record.key == profile.category_id)
        )
        if row:
            db.add(
                Record(tenant_id=actor.tenant_id, kind="profile_history", key=uid(), data=row.data)
            )
            row.data = profile.model_dump()
        else:
            db.add(
                Record(
                    tenant_id=actor.tenant_id,
                    kind="profile",
                    key=profile.category_id,
                    data=profile.model_dump(),
                )
            )
    return profile.model_dump()


async def chat(token: str, message: str, client_message_id: str | None = None) -> dict:
    from catalog_ai.chat_service import chat as process_chat

    return await process_chat(token, message, client_message_id)


async def save_settings(token: str, payload: dict) -> dict:
    from pydantic import BaseModel, ConfigDict, Field

    class Limits(BaseModel):
        model_config = ConfigDict(extra="forbid")
        monthly_tokens: int = Field(default=1000000, ge=0, le=100000000)
        max_products: int = Field(default=100, ge=1, le=100)
        retention_days: int = Field(default=90, ge=1, le=365)

    actor = await authorize(token, "admin", sensitive=True)
    values = Limits.model_validate(payload).model_dump()
    with database(actor.tenant_id, actor.user_id) as db:
        tenant = db.get(Tenant, actor.tenant_id)
        tenant.config = {**tenant.config, **values}
    return values


async def request_deletion(token: str, confirmed_account: str) -> dict:
    actor = await authorize(token, "admin", sensitive=True)
    if confirmed_account != actor.tenant_id:
        raise HTTPException(400, "Confirme o identificador exato da conta")
    with database(actor.tenant_id, actor.user_id) as db:
        tenant = db.get(Tenant, actor.tenant_id)
        tenant.config = {**tenant.config, "deletion_requested": now().isoformat()}
        for session in db.scalars(select(Session).where(Session.tenant_id == actor.tenant_id)):
            session.revoked = True
        for job in db.scalars(select(Job).where(Job.state.in_(["queued", "running"]))):
            job.cancel_requested = True
            if job.state == "queued":
                job.state = "cancelled"
    return {"state": "scheduled", "backupExpiryDays": 7}


async def conversations(token: str) -> list[dict]:
    actor = await authorize(token)
    with database(actor.tenant_id, actor.user_id) as db:
        rows = db.scalars(
            select(Record)
            .where(Record.kind == "conversation")
            .order_by(Record.created_at.desc(), Record.id.desc())
            .limit(50)
        )
        from catalog_ai.chat_service import public_entry

        return [public_entry(row) for row in rows]


async def latest_audit(token: str, product_ids: list[str] | None = None) -> dict | None:
    from sqlalchemy.dialects.postgresql import JSONB

    actor = await authorize(token)
    with database(actor.tenant_id, actor.user_id) as db:
        query = select(Job).order_by(Job.created_at.desc(), Job.id.desc()).limit(1)
        if product_ids:
            query = query.where(Job.product_ids.cast(JSONB).contains(product_ids))
        job = db.scalar(query)
        return job_data(job) if job else None

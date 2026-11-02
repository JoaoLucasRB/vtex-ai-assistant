import asyncio
import hashlib
import json
import logging
import uuid
from datetime import timedelta
from typing import TypedDict

import groq
import httpx
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from sqlalchemy import select, text

from catalog_ai.ai import PROMPT_VERSION, analyze
from catalog_ai.analyses import Parameters, aggregate, catalog_sections
from catalog_ai.analyses import result as analysis_result
from catalog_ai.analysis_sources import NativeSources
from catalog_ai.config import settings
from catalog_ai.db import Job, Observation, Record, Session, database, now
from catalog_ai.diagnostics import classify, configure_logging, emit, scope, writer
from catalog_ai.domain import CategoryProfile, Product
from catalog_ai.integrations import Catalog, verify_vtex
from catalog_ai.notifications import record_audit_outcome
from catalog_ai.rules import RULES_VERSION, audit
from catalog_ai.security import decrypt
from catalog_ai.token_budget import BudgetExceeded as BudgetExceeded
from catalog_ai.token_budget import reserve, settle

log = logging.getLogger("catalog_ai.worker")


class State(TypedDict, total=False):
    product: dict
    deterministic: list[dict]
    coverage: list[str]
    ai: dict


class Cancelled(Exception):
    pass


def transient_error(exc: Exception) -> bool:
    return (
        isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, groq.APIConnectionError))
        or getattr(exc, "status_code", None) in (429, 500, 502, 503, 504)
        or (
            isinstance(exc, httpx.HTTPStatusError)
            and exc.response.status_code in (429, 500, 502, 503, 504)
        )
    )


async def audit_product(tenant: str, job_id: str, product: Product, profile, peers):
    def deterministic(state: State):
        findings, coverage = audit(product, profile, peers)
        return {
            "deterministic": [f.model_dump(mode="json") for f in findings],
            "coverage": coverage,
        }

    async def inference(state: State):
        with database(tenant) as db:
            if db.get(Job, job_id).cancel_requested:
                raise Cancelled()
        if not settings().groq_api_key:
            return {"ai": {"findings": [], "partial": True, "reason": "groq_nao_configurado"}}
        # Reserve conservatively before sending; unconfirmed usage retains the reservation.
        amount = len(json.dumps(product.model_dump()).encode()) + 6000
        reservation = reserve(tenant, amount)
        try:
            with tracing_context(enabled=False):
                result = await analyze(product)
        except Exception as exc:
            code, status = classify(exc)
            emit(
                "output_validation",
                stage="ai",
                outcome="failure",
                severity="error",
                error_code=code,
                http_status=status,
            )
            with database(tenant) as db:
                attempts = db.get(Job, job_id).attempts
            if transient_error(exc) and attempts < 3:
                raise
            return {
                "ai": {
                    "findings": [],
                    "tokens": 0,
                    "partial": True,
                    "reason": "falha_na_inferencia",
                }
            }
        settle(tenant, reservation, result["tokens"])
        from catalog_ai.observability import audit_metric

        audit_metric(
            tenant,
            tokens=result["tokens"],
            findings=len(result["findings"]),
            partial=result["partial"],
        )
        return {"ai": result}

    graph = StateGraph(State)
    graph.add_node("rules", deterministic)
    graph.add_node("ai", inference)
    graph.add_edge(START, "rules")
    graph.add_edge("rules", "ai")
    graph.add_edge("ai", END)
    conninfo = settings().database_url.replace("postgresql+psycopg://", "postgresql://")
    async with await AsyncConnection.connect(
        conninfo,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options="-c app.tenant_id=" + tenant,
    ) as conn:
        saver = AsyncPostgresSaver(conn)
        workflow = graph.compile(checkpointer=saver)
        execution_version = hashlib.sha256(
            json.dumps(
                {
                    "snapshot": product.fingerprint(),
                    "profile": profile.model_dump() if profile else None,
                    "peers": sorted(p.fingerprint() for p in peers),
                    "prompt": PROMPT_VERSION,
                    "rules": RULES_VERSION,
                    "model": settings().groq_model,
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()[:24]
        config: RunnableConfig = {
            "configurable": {
                "thread_id": tenant + ":" + job_id + ":" + product.id + ":" + execution_version
            }
        }
        with tracing_context(enabled=False):
            checkpoint = await workflow.aget_state(config)
            return await workflow.ainvoke(
                None if checkpoint.values else State(product=product.model_dump()), config
            )


def claim(owner: str):
    with database() as db:
        return (
            db.execute(text("SELECT * FROM claim_job(:owner)"), {"owner": owner}).mappings().first()
        )


async def heartbeat(tenant: str, job_id: str, owner: str):
    while True:
        await asyncio.sleep(15)
        with database(tenant) as db:
            job = db.scalar(
                select(Job)
                .where(Job.id == job_id, Job.lease_owner == owner, Job.state == "running")
                .with_for_update()
            )
            if not job:
                return
            job.lease_until = now() + timedelta(seconds=90)


async def process(tenant: str, job_id: str, owner: str):
    with database(tenant) as db:
        job = db.get(Job, job_id)
        actor = db.get(Session, job.session_id)
        if (
            not actor
            or actor.revoked
            or actor.absolute_at <= now()
            or actor.user_id != job.owner_user_id
            or actor.tenant_id != tenant
        ):
            raise PermissionError("sessao_invalida")
        token = decrypt(actor.vtex_token)
        user = actor.user_id
        products = job.product_ids
    caps = await verify_vtex(tenant, token, user)
    if "audit" not in caps:
        raise PermissionError("permissao_revogada")
    last_verified = now()

    async def ensure_access():
        nonlocal last_verified
        with database(tenant) as db:
            current = db.get(Session, job.session_id)
            if not current or current.revoked or current.absolute_at <= now():
                raise PermissionError("sessao_revogada")
        if (now() - last_verified).total_seconds() >= 300:
            refreshed = await verify_vtex(tenant, token, user)
            if "audit" not in refreshed:
                raise PermissionError("permissao_revogada")
            last_verified = now()

    with database(tenant) as db:
        modular = db.get(Job, job_id).results.get("schemaVersion") == "2"
    if modular:
        await process_modular(tenant, job_id, owner, token, ensure_access)
        return
    catalog = Catalog.for_background(tenant, token)
    fetched = []
    for product_id in products:
        await ensure_access()
        with database(tenant) as db:
            job = db.get(Job, job_id)
            if job.cancel_requested:
                raise Cancelled()
            if product_id in job.results.get("products", {}):
                continue
        with scope(product_id=product_id):
            fetched.append(await catalog.product(product_id))
    with database(tenant) as db:
        peers = [
            Product.model_validate(r.data)
            for r in db.scalars(select(Record).where(Record.kind == "snapshot"))
        ]
    peers = [p for p in peers if p.id not in products] + fetched
    for product in fetched:
        await ensure_access()
        with database(tenant) as db:
            job = db.get(Job, job_id)
            if job.cancel_requested or job.lease_owner != owner:
                raise Cancelled()
            row = db.scalar(
                select(Record).where(Record.kind == "profile", Record.key == product.category_id)
            )
            profile = CategoryProfile.model_validate(row.data) if row else None
            cache_key = hashlib.sha256(
                (
                    product.fingerprint()
                    + json.dumps(profile.model_dump() if profile else {}, sort_keys=True)
                    + PROMPT_VERSION
                    + RULES_VERSION
                    + settings().groq_model
                ).encode()
            ).hexdigest()
            cached = db.scalar(
                select(Record).where(Record.kind == "cache", Record.key == cache_key)
            )
            cached_data = cached.data if cached else None
        if cached_data:
            fresh, coverage = audit(product, profile, peers)
            findings = [f.model_dump(mode="json") for f in fresh] + [
                f for f in cached_data["findings"] if f.get("origin") == "ai"
            ]
            result = {
                **cached_data,
                "coverage": coverage,
                "findings": [
                    {
                        **f,
                        "id": hashlib.sha256(
                            json.dumps(
                                {k: v for k, v in f.items() if k != "id"}, sort_keys=True
                            ).encode()
                        ).hexdigest()[:24],
                    }
                    for f in findings
                ],
            }
        else:
            with scope(product_id=product.id):
                state = await audit_product(tenant, job_id, product, profile, peers)
            # IDs include snapshot and rule so resumed runs do not duplicate findings.
            findings = state["deterministic"] + state["ai"]["findings"]
            unique = {}
            for f in findings:
                identifier = hashlib.sha256(json.dumps(f, sort_keys=True).encode()).hexdigest()[:24]
                unique[identifier] = {**f, "id": identifier}
            result = {
                "snapshot": product.model_dump(),
                "fingerprint": product.fingerprint(),
                "findings": list(unique.values()),
                "coverage": state["coverage"],
                "partial": state["ai"]["partial"],
                "reason": state["ai"].get("reason"),
                "model": settings().groq_model,
                "promptVersion": PROMPT_VERSION,
                "rulesVersion": RULES_VERSION,
                "profileVersion": profile.version if profile else None,
            }
        with database(tenant) as db:
            job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
            if job.lease_owner != owner:
                raise Cancelled()
            results = dict(job.results)
            results["products"] = {**results.get("products", {}), product.id: result}
            results["progress"] = len(results["products"]) / len(products)
            job.results = results
            snapshot = db.scalar(
                select(Record).where(Record.kind == "snapshot", Record.key == product.id)
            )
            if snapshot:
                snapshot.data = product.model_dump()
            else:
                db.add(
                    Record(
                        tenant_id=tenant, kind="snapshot", key=product.id, data=product.model_dump()
                    )
                )
            if not cached_data and not result["partial"]:
                db.add(Record(tenant_id=tenant, kind="cache", key=cache_key, data=result))
    with database(tenant) as db:
        job = db.get(Job, job_id)
        job.state = (
            "partial"
            if any(p["partial"] for p in job.results["products"].values())
            else "completed"
        )
        job.lease_until = None
        record_audit_outcome(db, job)
        final_state = job.state
    emit("job_finished", outcome="partial" if final_state == "partial" else "success")


async def process_modular(tenant, job_id, owner, token, ensure_access):
    """Persist each module independently. New source domains always use the user token."""
    with database(tenant) as db:
        job = db.get(Job, job_id)
        selected = job.results["requestedAnalyses"]
        parameters = Parameters.model_validate(job.results.get("parameters", {}))
        product_ids = job.product_ids
    catalog = Catalog(tenant, token)
    sources = NativeSources(tenant, token, parameters)

    def store(product_id, product_result):
        with database(tenant) as db:
            job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
            if job.lease_owner != owner or job.cancel_requested:
                raise Cancelled()
            results = dict(job.results)
            results["products"] = {**results.get("products", {}), product_id: product_result}
            done = sum(
                a["status"] not in ("queued", "running")
                for p in results["products"].values()
                for a in p.get("analyses", {}).values()
            )
            results["progress"] = done / (len(product_ids) * len(selected))
            job.results = results

    for product_id in product_ids:
        await ensure_access()
        with database(tenant) as db:
            job = db.get(Job, job_id)
            if job.cancel_requested or job.lease_owner != owner:
                raise Cancelled()
            previous = job.results.get("products", {}).get(product_id)
        if (
            previous
            and len(previous.get("analyses", {})) == len(selected)
            and all(a["status"] not in ("queued", "running") for a in previous["analyses"].values())
        ):
            continue
        with scope(product_id=product_id):
            try:
                product = await catalog.product(product_id)
            except Exception as exc:
                if transient_error(exc):
                    raise
                section = analysis_result(
                    "denied"
                    if isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code in (401, 403)
                    else "failed",
                    reason="catalog_source_failure",
                )
                failed = previous or {
                    "snapshot": {},
                    "findings": [],
                    "coverage": [],
                    "partial": True,
                    "analyses": {},
                }
                failed["analyses"] = {
                    kind: failed["analyses"].get(kind, section)
                    if failed["analyses"].get(kind, {}).get("status")
                    not in (None, "queued", "running")
                    else section
                    for kind in selected
                }
                store(
                    product_id,
                    failed,
                )
                continue
            current = previous or {
                "snapshot": product.model_dump(),
                "findings": [],
                "coverage": [],
                "partial": False,
                "analyses": {},
            }
            if current.get("snapshot", {}).get("id"):
                product = Product.model_validate(current["snapshot"])
            else:
                current["snapshot"] = product.model_dump()
                current["snapshotCapturedAt"] = now().isoformat()
                current["fingerprint"] = product.fingerprint()
                store(product_id, current)
            catalog_kinds = [
                kind
                for kind in selected
                if kind.startswith("catalog_")
                and current["analyses"].get(kind, {}).get("status") in (None, "queued", "running")
            ]
            if catalog_kinds:
                for kind in catalog_kinds:
                    current["analyses"][kind] = analysis_result("running")
                store(product_id, current)
                with database(tenant) as db:
                    row = db.scalar(
                        select(Record).where(
                            Record.kind == "profile", Record.key == product.category_id
                        )
                    )
                    profile = CategoryProfile.model_validate(row.data) if row else None
                    peers = [
                        Product.model_validate(r.data)
                        for r in db.scalars(select(Record).where(Record.kind == "snapshot"))
                        if r.key != product.id
                    ]
                try:
                    state: State
                    if catalog_kinds == ["catalog_seo"]:
                        objective, coverage = audit(product, profile, peers)
                        state = {
                            "deterministic": [f.model_dump(mode="json") for f in objective],
                            "coverage": coverage,
                            "ai": {"findings": [], "partial": False, "reason": None},
                        }
                    else:
                        state = await audit_product(tenant, job_id, product, profile, peers)
                    findings = state["deterministic"] + state["ai"]["findings"]
                    findings = [
                        {
                            **f,
                            "id": hashlib.sha256(
                                json.dumps(f, sort_keys=True).encode()
                            ).hexdigest()[:24],
                        }
                        for f in findings
                    ]
                    legacy = {
                        "findings": findings,
                        "partial": state["ai"]["partial"],
                        "coverage": state["coverage"],
                        "reason": state["ai"].get("reason"),
                        "rulesVersion": RULES_VERSION,
                        "promptVersion": PROMPT_VERSION,
                        "model": settings().groq_model,
                    }
                    current["analyses"].update(catalog_sections(legacy, catalog_kinds))
                    current["coverage"] = state["coverage"]
                except Cancelled:
                    raise
                except Exception as exc:
                    if transient_error(exc):
                        raise
                    for kind in catalog_kinds:
                        current["analyses"][kind] = analysis_result(
                            "failed", reason="catalog_analysis_failed"
                        )
                current["findings"] = [
                    f
                    for a in current["analyses"].values()
                    for f in (a.get("data") or {}).get("findings", [])
                ]
                current["partial"] = any(
                    a["status"] != "completed" for a in current["analyses"].values()
                )
                current["reason"] = next(
                    (
                        a.get("reasonCode")
                        for a in current["analyses"].values()
                        if a.get("reasonCode")
                    ),
                    None,
                )
                store(product_id, current)
            for kind in selected:
                if current["analyses"].get(kind, {}).get("status") not in (
                    None,
                    "queued",
                    "running",
                ):
                    continue
                await ensure_access()
                with database(tenant) as db:
                    job = db.get(Job, job_id)
                    if job.cancel_requested or job.lease_owner != owner:
                        raise Cancelled()
                current["analyses"][kind] = analysis_result("running")
                store(product_id, current)
                current["analyses"][kind] = await sources.collect(kind, product)
                current["partial"] = any(
                    a["status"] != "completed" for a in current["analyses"].values()
                )
                if any(not kind.startswith("catalog_") for kind in current["analyses"]):
                    # Older clients render only the legacy finding projection.
                    current["partial"] = True
                    current["reason"] = "typed_analysis_details_require_updated_client"
                store(product_id, current)
                if kind in ("pricing_promotions", "inventory_availability") and current["analyses"][
                    kind
                ].get("data"):
                    with database(tenant) as db:
                        job = db.get(Job, job_id)
                        exists = db.scalar(
                            select(Observation.id).where(
                                Observation.job_id == job_id,
                                Observation.product_id == product_id,
                                Observation.analysis_type == kind,
                            )
                        )
                        if not exists:
                            db.add(
                                Observation(
                                    tenant_id=tenant,
                                    owner_user_id=job.owner_user_id,
                                    job_id=job_id,
                                    product_id=product_id,
                                    analysis_type=kind,
                                    data=current["analyses"][kind],
                                )
                            )
            with database(tenant) as db:
                snapshot = db.scalar(
                    select(Record).where(Record.kind == "snapshot", Record.key == product.id)
                )
                if snapshot:
                    snapshot.data = product.model_dump()
                else:
                    db.add(
                        Record(
                            tenant_id=tenant,
                            kind="snapshot",
                            key=product.id,
                            data=product.model_dump(),
                        )
                    )
    with database(tenant) as db:
        job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job.lease_owner != owner or job.cancel_requested:
            raise Cancelled()
        job.state = aggregate(job.results["products"])
        job.lease_until = None
        record_audit_outcome(db, job)
        final = job.state
    emit(
        "job_finished",
        outcome="success"
        if final == "completed"
        else "partial"
        if final == "partial"
        else "failure",
    )


async def run_loop():
    owner = str(uuid.uuid4())
    last_collection_check = now() - timedelta(minutes=1)
    while True:
        item = claim(owner)
        if not item:
            if (now() - last_collection_check).total_seconds() >= 60:
                from catalog_ai.collection import enqueue_due

                try:
                    await enqueue_due(database)
                except Exception:
                    log.error("", exc_info=True)
                last_collection_check = now()
            await asyncio.sleep(2)
            continue
        tenant, job_id = item["tenant_id"], item["id"]
        with database(tenant) as db:
            attempts = db.get(Job, job_id).attempts
        with scope(tenant_id=tenant, audit_id=job_id, attempt=attempts):
            emit("job_recovered" if attempts > 1 else "job_started")
            pulse = asyncio.create_task(heartbeat(tenant, job_id, owner))
            try:
                await process(tenant, job_id, owner)
            except Exception as exc:
                transient = transient_error(exc)
                outcome = None
                with database(tenant) as db:
                    job = db.get(Job, job_id)
                    if job.lease_owner == owner:
                        job.state = (
                            "cancelled"
                            if isinstance(exc, Cancelled)
                            else (
                                "queued"
                                if transient and job.attempts < 3
                                else (
                                    aggregate(job.results.get("products", {}))
                                    if job.results.get("schemaVersion") == "2"
                                    else "partial"
                                    if job.results.get("products")
                                    else "failed"
                                )
                            )
                        )
                        job.results = {
                            **job.results,
                            "errors": job.results.get("errors", [])
                            + [{"type": type(exc).__name__, "attempt": job.attempts}],
                        }
                        if job.results.get("schemaVersion") == "2" and job.state != "queued":
                            import copy

                            final_results = copy.deepcopy(job.results)
                            for product in final_results.get("products", {}).values():
                                for kind, section in product.get("analyses", {}).items():
                                    if section["status"] in ("queued", "running"):
                                        product["analyses"][kind] = analysis_result(
                                            "skipped" if job.state == "cancelled" else "failed",
                                            reason="audit_cancelled"
                                            if job.state == "cancelled"
                                            else "audit_interrupted",
                                        )
                            job.results = final_results
                        delay = 2**job.attempts
                        if isinstance(exc, (httpx.HTTPStatusError, groq.APIStatusError)):
                            try:
                                delay = max(
                                    delay,
                                    min(3600, int(exc.response.headers.get("retry-after", delay))),
                                )
                            except ValueError:
                                pass
                        job.lease_until = (
                            now() + timedelta(seconds=delay) if job.state == "queued" else None
                        )
                        record_audit_outcome(db, job)
                        outcome = job.state
                if outcome is None:
                    continue
                emit(
                    "job_retry" if outcome == "queued" else "job_finished",
                    outcome="retry"
                    if outcome == "queued"
                    else "cancelled"
                    if outcome == "cancelled"
                    else "partial"
                    if outcome == "partial"
                    else "failure",
                    severity="warning",
                    error_code=classify(exc)[0],
                )
            finally:
                pulse.cancel()
                try:
                    await pulse
                except asyncio.CancelledError:
                    pass


async def main():
    configure_logging("worker")
    writer.start()
    emit("startup")
    try:
        await run_loop()
    finally:
        emit("shutdown")
        await asyncio.to_thread(writer.close)


if __name__ == "__main__":
    import sys

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main())
    except Exception:
        log.error("", exc_info=True)
        raise SystemExit(1) from None

"""Durable, tenant-scoped chat messages recorded with the final job transaction."""

from sqlalchemy.dialects.postgresql import insert

from catalog_ai.db import Job, Record, now, uid


def record_audit_outcome(db, job: Job):
    labels = {
        "completed": "concluída",
        "failed": "falhou",
        "partial": "finalizada parcialmente",
        "cancelled": "cancelada",
    }
    if job.state not in labels or not job.owner_user_id:
        return
    count = sum(
        len(p.get("findings", []))
        + sum(len(a.get("issues", [])) for a in p.get("analyses", {}).values())
        for p in job.results.get("products", {}).values()
    )
    answer = f"Auditoria {job.id}: {labels[job.state]}. "
    if job.state == "completed":
        products = len(job.product_ids)
        answer += f"{products} {'produto analisado' if products == 1 else 'produtos analisados'}; "
        answer += f"{count} {'apontamento' if count == 1 else 'apontamentos'}. "
    elif job.state == "partial":
        answer += "Há etapas incompletas; os resultados disponíveis não representam aprovação. "
    elif job.state == "failed":
        answer += "Não foi possível concluir a análise. "
    answer += "Consulte os detalhes da auditoria."
    stamp = now()
    identifier = uid()
    db.execute(
        insert(Record)
        .values(
            id=identifier,
            tenant_id=job.tenant_id,
            owner_user_id=job.owner_user_id,
            kind="conversation",
            key="audit-outcome:" + job.id,
            created_at=stamp,
            data={
                "id": identifier,
                "type": "audit_status",
                "auditId": job.id,
                "state": job.state,
                "message": "",
                "answer": answer,
                "at": stamp.isoformat(),
            },
        )
        .on_conflict_do_nothing()
    )

"""Opt-in six-hour observations, authorized by the owner's current native session."""

from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, text

from catalog_ai.analyses import Parameters, initial_results
from catalog_ai.db import CollectionSchedule, Job, Session, database, now, uid
from catalog_ai.integrations import verify_vtex
from catalog_ai.security import authorize, decrypt


async def configure(
    token: str, product_ids: list[str], enabled: bool, parameters: dict | None = None
):
    actor = await authorize(token, "audit", sensitive=True)
    if not 0 < len(set(product_ids)) <= 100 or any(not p.isdigit() for p in product_ids):
        raise HTTPException(400, "Selecione entre 1 e 100 produtos")
    try:
        context = Parameters.model_validate(parameters or {}).model_dump(mode="json")
    except ValueError:
        raise HTTPException(400, "Contexto inválido") from None
    with database(actor.tenant_id, actor.user_id) as db:
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:tenant))"), {"tenant": actor.tenant_id}
        )
        others = list(db.execute(text("SELECT collection_product_count()")))
        row = db.scalar(
            select(CollectionSchedule).where(CollectionSchedule.owner_user_id == actor.user_id)
        )
        previous_count = len(row.product_ids) if row and row.enabled else 0
        if enabled and others[0][0] - previous_count + len(set(product_ids)) > 100:
            raise HTTPException(409, "Limite de coleta da conta excedido")
        if not row:
            row = CollectionSchedule(tenant_id=actor.tenant_id, owner_user_id=actor.user_id)
            db.add(row)
        row.product_ids = list(dict.fromkeys(product_ids))
        row.parameters = context
        row.enabled = enabled
        row.state = "scheduled" if enabled else "disabled"
        row.next_at = now()
        row.updated_at = now()
    return await configuration(token)


async def configuration(token: str):
    actor = await authorize(token)
    with database(actor.tenant_id, actor.user_id) as db:
        row = db.scalar(
            select(CollectionSchedule).where(CollectionSchedule.owner_user_id == actor.user_id)
        )
        return (
            {
                "enabled": row.enabled,
                "productIds": row.product_ids,
                "state": row.state,
                "nextAt": row.next_at.isoformat(),
                "intervalHours": 6,
            }
            if row
            else {"enabled": False, "productIds": [], "state": "disabled", "intervalHours": 6}
        )


async def enqueue_due(runtime_database=database):
    """Only called by worker; scoped function discovers tenants, not private activity."""
    with runtime_database() as db:
        tenants = list(db.execute(text("SELECT tenant_id FROM due_collection_accounts()")))
    for (tenant,) in tenants:
        with runtime_database(tenant) as db:
            rows = list(
                db.scalars(
                    select(CollectionSchedule).where(
                        CollectionSchedule.enabled.is_(True), CollectionSchedule.next_at <= now()
                    )
                )
            )
            identifiers = [row.id for row in rows]
        for identifier in identifiers:
            with runtime_database(tenant) as db:
                row = db.get(CollectionSchedule, identifier)
                actor = db.scalar(
                    select(Session)
                    .where(
                        Session.tenant_id == tenant,
                        Session.user_id == row.owner_user_id,
                        Session.revoked.is_(False),
                        Session.absolute_at > now(),
                    )
                    .order_by(Session.verified_at.desc())
                    .limit(1)
                )
                if not actor:
                    row.state = "paused_session_expired"
                    row.next_at = now() + timedelta(minutes=5)
                    continue
                actor_id, user, token = actor.id, actor.user_id, decrypt(actor.vtex_token)
            try:
                caps = await verify_vtex(tenant, token, user)
                if "audit" not in caps:
                    raise PermissionError()
            except Exception:
                with runtime_database(tenant) as db:
                    row = db.get(CollectionSchedule, identifier)
                    row.state = "paused_authorization"
                    row.next_at = now() + timedelta(minutes=5)
                continue
            with runtime_database(tenant) as db:
                db.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:tenant))"), {"tenant": tenant}
                )
                row = db.scalar(
                    select(CollectionSchedule)
                    .where(CollectionSchedule.id == identifier)
                    .with_for_update()
                )
                if not row.enabled or row.next_at > now():
                    continue
                # Worker tenant RLS sees active jobs across owners, returns no data to API.
                if db.scalar(select(Job.id).where(Job.state.in_(["queued", "running"])).limit(1)):
                    continue
                slot = int(now().timestamp()) // (6 * 3600)
                key = f"collection:{identifier}:{slot}"
                prior = db.scalar(
                    select(Job.id).where(Job.owner_user_id == user, Job.idempotency_key == key)
                )
                if not prior:
                    db.add(
                        Job(
                            id=uid(),
                            tenant_id=tenant,
                            owner_user_id=user,
                            session_id=actor_id,
                            product_ids=row.product_ids,
                            idempotency_key=key,
                            request_hash=key,
                            state="queued",
                            results={
                                **initial_results(
                                    ["pricing_promotions", "inventory_availability"],
                                    row.product_ids,
                                    row.parameters,
                                ),
                                "backgroundCollection": True,
                            },
                            attempts=0,
                        )
                    )
                row.state = "scheduled"
                row.next_at = now() + timedelta(hours=6)

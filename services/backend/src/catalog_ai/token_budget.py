"""Account-wide model quota shared by chat and catalog auditing."""

from sqlalchemy import select, text

from catalog_ai.config import settings
from catalog_ai.db import Record, Tenant, database, now, uid
from catalog_ai.diagnostics import emit


class BudgetExceeded(Exception):
    pass


def reserve(tenant: str, amount: int) -> str:
    month = now().strftime("%Y-%m")
    key = uid()
    with database(tenant) as db:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": tenant + month})
        used = sum(
            r.data.get("tokens", 0)
            for r in db.scalars(select(Record).where(Record.kind == "usage"))
            if r.data.get("month") == month
        )
        limit = db.get(Tenant, tenant).config.get("monthly_tokens", settings().monthly_token_limit)
        if used + amount > limit:
            emit(
                "budget_blocked",
                stage="ai",
                outcome="failure",
                severity="warning",
                error_code="budget_blocked",
            )
            raise BudgetExceeded()
        db.add(
            Record(
                tenant_id=tenant,
                kind="usage",
                key=key,
                data={"month": month, "tokens": amount, "reserved": True},
            )
        )
    return key


def settle(tenant: str, key: str, amount: int):
    with database(tenant) as db:
        row = db.scalar(
            select(Record).where(Record.kind == "usage", Record.key == key).with_for_update()
        )
        row.data = {**row.data, "tokens": amount, "reserved": False}

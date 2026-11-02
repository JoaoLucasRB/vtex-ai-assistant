"""Admin-only diagnostic retrieval shared by public adapters and the CLI."""

import base64
import json
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, tuple_

from catalog_ai.db import DiagnosticEvent, database
from catalog_ai.diagnostics import Event
from catalog_ai.security import authorize


async def diagnostic_events(
    token: str,
    *,
    audit_id: str | None = None,
    product_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    severity: str | None = None,
    error_code: str | None = None,
    after: str | None = None,
    first: int = 50,
) -> dict:
    actor = await authorize(token, "admin", sensitive=True)
    if (
        not 1 <= first <= 100
        or (since and since.tzinfo is None)
        or (until and until.tzinfo is None)
    ):
        raise HTTPException(400, "Filtros de diagnóstico inválidos")
    if since and until and since > until:
        raise HTTPException(400, "Período inválido")
    if severity and severity not in ("info", "warning", "error"):
        raise HTTPException(400, "Severidade inválida")
    with database(actor.tenant_id) as db:
        query = select(DiagnosticEvent).order_by(
            DiagnosticEvent.created_at.desc(), DiagnosticEvent.id.desc()
        )
        for column, value in (
            (DiagnosticEvent.audit_id, audit_id),
            (DiagnosticEvent.product_id, product_id),
            (DiagnosticEvent.severity, severity),
            (DiagnosticEvent.error_code, error_code),
        ):
            if value is not None:
                if len(value) > 100:
                    raise HTTPException(400, "Filtro inválido")
                query = query.where(column == value)
        if since:
            query = query.where(DiagnosticEvent.created_at >= since)
        if until:
            query = query.where(DiagnosticEvent.created_at <= until)
        if after:
            try:
                if len(after) > 300:
                    raise ValueError()
                stamp, identifier = json.loads(base64.b64decode(after, validate=True))
                stamp = datetime.fromisoformat(stamp)
                if stamp.tzinfo is None:
                    raise ValueError()
                identifier = str(UUID(identifier))
            except Exception:
                raise HTTPException(400, "Cursor inválido") from None
            query = query.where(
                tuple_(DiagnosticEvent.created_at, DiagnosticEvent.id) < (stamp, identifier)
            )
        rows = list(db.scalars(query.limit(first + 1)))
        visible = rows[:first]
        cursor = (
            base64.b64encode(
                json.dumps([visible[-1].created_at.isoformat(), visible[-1].id]).encode()
            ).decode()
            if visible
            else None
        )
        return {
            "nodes": [
                Event.model_validate(row.data).model_dump(mode="json", exclude_none=True)
                for row in visible
            ],
            "endCursor": cursor,
            "hasNextPage": len(rows) > first,
        }

import os
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from catalog_ai.db import Job, Record, database, uid
from catalog_ai.notifications import record_audit_outcome
from catalog_ai.services import start_audit

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required"
)


@pytest.mark.parametrize(
    "state,label",
    [
        ("completed", "concluída"),
        ("failed", "falhou"),
        ("partial", "parcialmente"),
        ("cancelled", "cancelada"),
    ],
)
async def test_terminal_messages_are_persisted_once_and_tenant_isolated(actors, state, label):
    a, b = actors
    with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit"])):
        report = await start_audit(a["accessToken"], ["123"], uid())
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        job.state = state
        job.results = {
            "products": {"123": {"findings": [{}]}},
            "errors": [{"token": "must-not-leak"}],
        }
        record_audit_outcome(db, job)
        record_audit_outcome(db, job)
    with database(a["account"], a.get("userId", "test-user")) as db:
        rows = list(db.scalars(select(Record).where(Record.kind == "conversation")))
        assert len(rows) == 1
        assert rows[0].data["message"] == ""
        assert label in rows[0].data["answer"] and report["id"] in rows[0].data["answer"]
        assert "must-not-leak" not in str(rows[0].data)
        if state == "partial":
            assert "não representam aprovação" in rows[0].data["answer"]
    with database(b["account"], b.get("userId", "test-user")) as db:
        assert not list(db.scalars(select(Record).where(Record.kind == "conversation")))


async def test_transient_failures_and_rollbacks_do_not_send_terminal_messages(actors):
    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit"])):
        report = await start_audit(a["accessToken"], ["123"], uid())
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        for state in ["queued", "running"]:
            job.state = state
            record_audit_outcome(db, job)
    with pytest.raises(RuntimeError), database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        job.state = "completed"
        record_audit_outcome(db, job)
        raise RuntimeError("rollback")
    with database(a["account"], a.get("userId", "test-user")) as db:
        assert not list(db.scalars(select(Record).where(Record.kind == "conversation")))

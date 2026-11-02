import importlib.util
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from test_postgres import make_session

from catalog_ai.db import Job, Record, Session, database, now, uid
from catalog_ai.main import create_app
from catalog_ai.notifications import record_audit_outcome
from catalog_ai.protocols import TenantTaskStore, audit_status, protocol_token
from catalog_ai.security import digest
from catalog_ai.services import (
    cancel_audit,
    chat,
    conversations,
    export_audit,
    get_audit,
    list_audits,
    review,
    start_audit,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required"
)


@pytest.fixture
def people():
    account = "privacy-" + uid()[:8]
    return make_session(account, "alice-id"), make_session(account, "bob-id")


@pytest.fixture(autouse=True)
def verified_permissions():
    with patch(
        "catalog_ai.security.verify_vtex",
        AsyncMock(return_value=["read", "audit", "review", "admin", "write"]),
    ):
        yield


async def completed(a, key=None):
    job = await start_audit(a["accessToken"], ["539"], key or uid())
    with database(a["account"], a["userId"]) as db:
        row = db.get(Job, job["id"])
        row.state = "completed"
        row.results = {
            "products": {
                "539": {
                    "snapshot": {"name": "Private"},
                    "findings": [
                        {
                            "id": "f",
                            "field": "name",
                            "product_id": "539",
                            "rule": "test",
                            "evidence": [],
                            "suggestion": "Private",
                        }
                    ],
                }
            }
        }
    return job


async def test_private_chat_history_is_stable_across_sessions_and_email_changes(people):
    a, b = people
    await chat(a["accessToken"], "alice-private-message")
    await chat(b["accessToken"], "bob-private-message")
    again = make_session(a["account"], a["userId"])
    assert [r["message"] for r in await conversations(again["accessToken"])] == [
        "alice-private-message"
    ]
    assert [r["message"] for r in await conversations(b["accessToken"])] == ["bob-private-message"]
    with database(a["account"]) as db:
        assert not list(db.scalars(select(Record).where(Record.kind == "conversation")))
    with database(a["account"], a["userId"]) as db:
        assert len(list(db.scalars(select(Record).where(Record.kind == "conversation")))) == 1


async def test_private_audits_reviews_exports_status_and_cancellation_even_for_admins(people):
    a, b = people
    job = await completed(a)
    await review(a["accessToken"], job["id"], "f", "approved")
    assert "Private" in await export_audit(a["accessToken"], job["id"], "json")
    assert len((await list_audits(a["accessToken"]))["nodes"]) == 1
    assert (await list_audits(b["accessToken"]))["nodes"] == []
    for work in (
        get_audit(b["accessToken"], job["id"]),
        cancel_audit(b["accessToken"], job["id"]),
        review(b["accessToken"], job["id"], "f", "approved"),
        export_audit(b["accessToken"], job["id"], "json"),
    ):
        with pytest.raises(HTTPException) as error:
            await work
        assert error.value.status_code == 404
    context = protocol_token.set(b["accessToken"])
    try:
        with pytest.raises(HTTPException) as error:
            await audit_status(job["id"])
        assert error.value.status_code == 404
    finally:
        protocol_token.reset(context)


async def test_account_wide_job_limit_and_user_scoped_idempotency(people):
    a, b = people
    first = await start_audit(a["accessToken"], ["539"], "same-key")
    with pytest.raises(HTTPException) as error:
        await start_audit(b["accessToken"], ["539"], "same-key")
    assert error.value.status_code == 409 and first["id"] not in str(error.value.detail)
    with database(a["account"], a["userId"]) as db:
        db.get(Job, first["id"]).state = "completed"
    second = await start_audit(b["accessToken"], ["539"], "same-key")
    assert second["id"] != first["id"]
    assert (await start_audit(a["accessToken"], ["539"], "same-key"))["id"] == first["id"]


async def test_rls_blocks_private_rows_and_owner_reassignment_but_keeps_shared_catalog(people):
    a, b = people
    job = await completed(a)
    await chat(a["accessToken"], "private")
    with database(a["account"], a["userId"]) as db:
        db.add(Record(tenant_id=a["account"], kind="profile", key="shared-category", data={}))
        record = db.scalar(select(Record).where(Record.kind == "conversation"))
        identifier = record.id
    with database(a["account"], b["userId"]) as db:
        assert db.get(Job, job["id"]) is None
        assert db.get(Record, identifier) is None
        assert db.scalar(select(Record).where(Record.kind == "profile")) is not None
    for model, identifier in ((Job, job["id"]), (Record, identifier)):
        with pytest.raises(Exception), database(a["account"], a["userId"]) as db:
            db.get(model, identifier).owner_user_id = b["userId"]
    with database(a["account"]) as db:
        assert not list(db.scalars(select(Job)))
        assert not list(db.scalars(select(Record).where(Record.kind == "conversation")))
        assert (
            db.execute(text("SELECT pg_has_role(current_user,'catalog_worker','MEMBER')")).scalar()
            is False
        )


async def test_notifications_are_private_after_creator_session_expires(people):
    a, b = people
    job = await completed(a)
    with database() as db:
        source = db.scalar(select(Session).where(Session.access_hash == digest(a["accessToken"])))
        source.expires_at = now() - timedelta(seconds=1)
    from catalog_ai import worker

    with worker.database(a["account"]) as db:
        record_audit_outcome(db, db.get(Job, job["id"]))
        record_audit_outcome(db, db.get(Job, job["id"]))
    again = make_session(a["account"], a["userId"])
    own = await conversations(again["accessToken"])
    assert len(own) == 1 and own[0]["auditId"] == job["id"]
    assert await conversations(b["accessToken"]) == []


async def test_a2a_task_storage_does_not_expose_or_delete_another_users_task(people):
    from a2a.types import Task, TaskState, TaskStatus

    a, b = people
    job = await completed(a)
    task = Task(
        id=uid(),
        context_id=uid(),
        status=TaskStatus(state=TaskState.completed),
        metadata={"auditId": job["id"]},
    )
    store = TenantTaskStore()
    context = protocol_token.set(a["accessToken"])
    await store.save(task)
    protocol_token.reset(context)
    context = protocol_token.set(b["accessToken"])
    assert await store.get(task.id) is None
    await store.delete(task.id)
    with pytest.raises(HTTPException):
        await store.save(task)
    protocol_token.reset(context)
    context = protocol_token.set(a["accessToken"])
    assert (await store.get(task.id)).id == task.id
    protocol_token.reset(context)


async def test_graphql_direct_ids_and_progress_do_not_bypass_owner(people):
    from catalog_ai.graphql_api import Progress

    a, b = people
    job = await completed(a)
    with TestClient(create_app()) as client:
        result = client.post(
            "/graphql",
            json={"query": "query($id:String!){audit(id:$id)}", "variables": {"id": job["id"]}},
            headers={"Authorization": "Bearer " + b["accessToken"]},
        ).json()
        assert result.get("errors") and result.get("data") is None
        assert "Private" not in str(result)
    from types import SimpleNamespace

    info = SimpleNamespace(
        context={"connection_params": {"Authorization": "Bearer " + b["accessToken"]}}
    )
    stream = Progress().audit_progress(info, id=job["id"])
    with pytest.raises(HTTPException):
        await anext(stream)


async def test_backfill_hides_ambiguous_records_and_preserves_original_review_author(people):
    url = os.environ.get("MIGRATION_DATABASE_URL", "")
    if not url.endswith("/catalog_ai_test"):
        pytest.skip("isolated owner URL required")
    a, b = people
    job = await completed(a)
    identifiers = {name: uid() for name in ("authored", "notice", "review", "ambiguous", "write")}
    from catalog_ai import worker

    with worker.database(a["account"]) as db:
        db.get(Job, job["id"]).owner_user_id = None
        for name in identifiers:
            kind = "review" if name == "review" else "write" if name == "write" else "conversation"
            data = (
                {"user": a["userId"]}
                if name == "authored"
                else {"auditId": job["id"]}
                if name == "notice"
                else {"jobId": job["id"], "actor": b["userId"]}
                if name in ("review", "write")
                else {}
            )
            db.add(
                Record(
                    id=identifiers[name],
                    tenant_id=a["account"],
                    owner_user_id=None,
                    kind=kind,
                    key=uid(),
                    data=data,
                )
            )
    path = Path(__file__).parents[1] / "migrations/versions/0005_private_activity.py"
    spec = importlib.util.spec_from_file_location("privacy_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            module.backfill_ownership(connection)
    finally:
        engine.dispose()
    with database(a["account"], a["userId"]) as db:
        for name in ("authored", "notice", "review"):
            assert db.get(Record, identifiers[name]).owner_user_id == a["userId"]
        assert db.get(Record, identifiers["review"]).data["actor"] == b["userId"]
        for name in ("ambiguous", "write"):
            assert db.get(Record, identifiers[name]) is None
    with database(a["account"], b["userId"]) as db:
        for identifier in identifiers.values():
            assert db.get(Record, identifier) is None


async def test_private_write_requests_cannot_be_previewed_or_applied_by_another_user(people):
    from catalog_ai import writeback
    from catalog_ai.config import settings

    a, b = people
    job = await completed(a)
    await review(a["accessToken"], job["id"], "f", "approved")
    change = await writeback.preview(a["accessToken"], job["id"], "f")
    with pytest.raises(HTTPException) as error:
        await writeback.preview(b["accessToken"], job["id"], "f")
    assert error.value.status_code == 404
    with (
        patch.object(settings(), "write_enabled", True),
        patch("catalog_ai.writeback.Catalog.permission", AsyncMock(return_value=True)),
        patch("catalog_ai.writeback.Catalog.raw", AsyncMock()) as raw,
    ):
        with pytest.raises(HTTPException) as error:
            await writeback.apply(b["accessToken"], change["id"], "Private")
        assert error.value.status_code == 404
        raw.assert_not_called()


async def test_account_token_budget_remains_shared_across_private_users(people):
    from catalog_ai import worker
    from catalog_ai.config import settings

    a, b = people
    with patch.object(settings(), "monthly_token_limit", 100):
        worker.reserve(a["account"], 90)
        with pytest.raises(worker.BudgetExceeded):
            worker.reserve(b["account"], 11)


async def test_private_record_cannot_be_relabelled_as_shared(people):
    a, _ = people
    await chat(a["accessToken"], "private")
    with pytest.raises(Exception), database(a["account"], a["userId"]) as db:
        row = db.scalar(select(Record).where(Record.kind == "conversation"))
        row.kind = "cache"

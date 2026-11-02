import os
from datetime import timedelta
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import text
from test_postgres import allowed

from catalog_ai import worker, writeback
from catalog_ai.config import settings
from catalog_ai.db import Job, Record, database, now, uid
from catalog_ai.domain import Product
from catalog_ai.services import start_audit

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL integration database required"
)


async def test_persisted_workflow_resumes_without_second_model_call(actors):
    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        job = await start_audit(a["accessToken"], ["123"], uid())
    calls = []

    async def analyze(product):
        calls.append(product.id)
        return {"findings": [], "tokens": 15, "partial": False, "reason": None}

    p = Product(id="123", name="Produto", description="Descrição de teste")
    worker_url = os.environ.get(
        "TEST_WORKER_DATABASE_URL",
        "postgresql+psycopg://catalog_worker@127.0.0.1:55432/catalog_ai_test",
    )
    with (
        patch.object(settings(), "database_url", worker_url),
        patch.object(settings(), "groq_api_key", "test-only"),
        patch("catalog_ai.worker.analyze", analyze),
    ):
        first = await worker.audit_product(a["account"], job["id"], p, None, [])
        second = await worker.audit_product(a["account"], job["id"], p, None, [])
        assert calls == ["123"]
        changed = p.model_copy(update={"name": "Produto atualizado"})
        third = await worker.audit_product(a["account"], job["id"], changed, None, [])
    assert first == second
    assert calls == ["123", "123"]
    assert third["product"]["name"] == "Produto atualizado"
    import psycopg

    with psycopg.connect(
        worker_url.replace("postgresql+psycopg://", "postgresql://"),
        options="-c app.tenant_id=" + a["account"],
    ) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM checkpoints WHERE thread_id LIKE %s", (a["account"] + ":%",)
            ).fetchone()[0]
            > 0
        )


async def test_budget_reservation_is_tenant_scoped(actors):
    a, b = actors
    with patch.object(settings(), "monthly_token_limit", 100):
        worker.reserve(a["account"], 90)
        with pytest.raises(worker.BudgetExceeded):
            worker.reserve(a["account"], 11)
        worker.reserve(b["account"], 90)


async def prepare_change(a):
    with patch("catalog_ai.security.verify_vtex", allowed):
        job = await start_audit(a["accessToken"], ["123"], uid())
    with database(a["account"], a.get("userId", "test-user")) as db:
        row = db.get(Job, job["id"])
        row.state = "completed"
        row.results = {
            "products": {
                "123": {
                    "snapshot": {"name": "Antes"},
                    "findings": [
                        {
                            "id": "f1",
                            "product_id": "123",
                            "field": "name",
                            "suggestion": "Depois",
                            "evidence": [{"field": "name", "value": "Antes"}],
                        }
                    ],
                }
            }
        }
        db.add(
            Record(
                tenant_id=a["account"],
                kind="review",
                key=uid(),
                data={
                    "jobId": job["id"],
                    "findingId": "f1",
                    "decision": "approved",
                    "actor": a["userId"],
                },
            )
        )
    with patch("catalog_ai.security.verify_vtex", allowed):
        return await writeback.preview(a["accessToken"], job["id"], "f1")


class FakeCatalog:
    state = {"Name": "Antes"}
    calls = 0
    config = {"write_resource": "test-resource"}

    def __init__(self, *args):
        pass

    async def permission(self, *args):
        return True

    async def raw(self, *args):
        return dict(self.state)

    async def request(self, method, route, **kwargs):
        type(self).calls += 1
        type(self).state = dict(kwargs["json"])


async def test_write_conflict_and_exact_confirmation(actors):
    from fastapi import HTTPException

    a, _ = actors
    change = await prepare_change(a)
    FakeCatalog.state = {"Name": "Editado externamente"}
    FakeCatalog.calls = 0
    with (
        patch("catalog_ai.security.verify_vtex", allowed),
        patch("catalog_ai.writeback.Catalog", FakeCatalog),
        patch.object(settings(), "write_enabled", True),
    ):
        with pytest.raises(HTTPException):
            await writeback.apply(a["accessToken"], change["id"], "Outro valor")
        result = await writeback.apply(a["accessToken"], change["id"], "Depois")
    assert result["state"] == "conflict"
    assert FakeCatalog.calls == 0


async def test_write_is_idempotent_and_preserves_history(actors):
    a, _ = actors
    change = await prepare_change(a)
    FakeCatalog.state = {"Name": "Antes"}
    FakeCatalog.calls = 0
    with (
        patch("catalog_ai.security.verify_vtex", allowed),
        patch("catalog_ai.writeback.Catalog", FakeCatalog),
        patch.object(settings(), "write_enabled", True),
    ):
        first = await writeback.apply(a["accessToken"], change["id"], "Depois")
        second = await writeback.apply(a["accessToken"], change["id"], "Depois")
    assert first["state"] == second["state"] == "applied"
    assert FakeCatalog.calls == 1
    assert first["before"] == "Antes" and first["after"] == "Depois"


async def test_api_role_cannot_claim_jobs():
    from sqlalchemy.exc import ProgrammingError

    with pytest.raises(ProgrammingError):
        with database() as db:
            db.execute(text("SELECT * FROM claim_job('untrusted')"))


async def test_worker_completes_user_token_audit_without_app_credentials(actors):
    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        report = await start_audit(a["accessToken"], ["123"], uid())
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        job.lease_owner = "test-worker"
        job.state = "running"

    calls = []

    def respond(request):
        calls.append(request)
        if request.url.path == "/api/catalog/pvt/product/123":
            return httpx.Response(
                200,
                json={
                    "Id": 123,
                    "Name": "Produto",
                    "Description": "Descrição",
                    "CategoryId": 1,
                    "BrandId": 1,
                },
            )
        if request.url.path == "/api/catalog/pvt/brand/1":
            return httpx.Response(200, json={"Name": "Marca"})
        return httpx.Response(200, json=[])

    async def analysis(*args):
        return {
            "deterministic": [],
            "coverage": [],
            "ai": {
                "findings": [],
                "partial": False,
                "reason": None,
            },
        }

    client_class = httpx.AsyncClient
    with (
        patch.object(settings(), "vtex_credentials_json", "{}"),
        patch("catalog_ai.worker.verify_vtex", allowed),
        patch("catalog_ai.worker.audit_product", analysis),
        patch(
            "catalog_ai.integrations.httpx.AsyncClient",
            side_effect=lambda **kwargs: client_class(transport=httpx.MockTransport(respond)),
        ),
    ):
        await worker.process(a["account"], report["id"], "test-worker")
    assert calls
    assert all(r.headers["VtexIdclientAutCookie"] == "test-token" for r in calls)
    assert all("X-VTEX-API-AppKey" not in r.headers for r in calls)
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        assert job.state == "completed"
        assert "123" in job.results["products"]


async def test_worker_claim_recovers_expired_lease_and_stops_after_three_attempts(actors):
    from datetime import datetime, timezone

    import psycopg

    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        report = await start_audit(a["accessToken"], ["1"], uid())
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        job.created_at = datetime(1000, 1, 1, tzinfo=timezone.utc)
    url = os.environ.get(
        "TEST_WORKER_DATABASE_URL",
        "postgresql+psycopg://catalog_worker@127.0.0.1:55432/catalog_ai_test",
    ).replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT id FROM claim_job('worker-one')").fetchone()[0] == report["id"]
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        assert job.attempts == 1 and job.lease_owner == "worker-one"
        job.lease_until = now() - timedelta(seconds=1)
    with psycopg.connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT id FROM claim_job('worker-two')").fetchone()[0] == report["id"]
    with database(a["account"], a.get("userId", "test-user")) as db:
        job = db.get(Job, report["id"])
        assert job.attempts == 2
        job.attempts = 3
        job.lease_until = now() - timedelta(seconds=1)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT id FROM claim_job('worker-three')").fetchone()
    with database(a["account"], a.get("userId", "test-user")) as db:
        assert db.get(Job, report["id"]).state == "failed"

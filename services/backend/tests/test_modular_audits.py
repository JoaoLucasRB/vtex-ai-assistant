import os
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from test_postgres import make_session

from catalog_ai import collection, services, worker
from catalog_ai.analyses import AnalysisResult, result
from catalog_ai.db import CollectionSchedule, Job, Observation, database, now, uid
from catalog_ai.domain import Product

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="Isolated PostgreSQL required"
)


@pytest.fixture(autouse=True)
def verified():
    with (
        patch(
            "catalog_ai.security.verify_vtex", AsyncMock(return_value=["read", "audit", "review"])
        ),
        patch(
            "catalog_ai.collection.verify_vtex", AsyncMock(return_value=["read", "audit", "review"])
        ),
    ):
        yield


async def test_generic_request_clarifies_then_selects_only_requested_type(actors):
    from catalog_ai import chat_ai

    a, _ = actors
    with patch(
        "catalog_ai.chat_ai.interpret",
        AsyncMock(return_value=chat_ai.Intent(kind="audit", language="en", product_ids=["539"])),
    ):
        answer = await services.chat(a["accessToken"], "Audit product 539", str(uuid4()))
    assert "Which analysis" in answer["answer"]
    with database(a["account"], a["userId"]) as db:
        assert db.scalar(select(Job)) is None
    with patch(
        "catalog_ai.chat_ai.interpret",
        AsyncMock(
            return_value=chat_ai.Intent(kind="audit", language="en", analyses=["catalog_seo"])
        ),
    ):
        answer = await services.chat(a["accessToken"], "Catalog SEO please", str(uuid4()))
    report = await services.get_audit(a["accessToken"], answer["auditId"])
    assert report["productIds"] == ["539"]
    assert report["requestedAnalyses"] == ["catalog_seo"]


async def test_request_hash_includes_types_and_context_and_sources_remain_private(actors):
    a, _ = actors
    other = make_session(a["account"], user="second-user")
    key = uid()
    created = await services.start_audit(a["accessToken"], ["539"], key, ["inventory_availability"])
    with pytest.raises(HTTPException) as conflict:
        await services.start_audit(a["accessToken"], ["539"], key, ["catalog_seo"])
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException) as denied:
        await services.get_audit(other["accessToken"], created["id"])
    assert denied.value.status_code == 404


async def test_standalone_seo_uses_objective_rules_without_model_or_budget(actors):
    a, _ = actors
    created = await services.start_audit(a["accessToken"], ["1936"], uid(), ["catalog_seo"])
    with database(a["account"], a["userId"]) as db:
        job = db.get(Job, created["id"])
        job.state, job.lease_owner = "running", "seo-test"
    product = Product(
        id="1936",
        name="Licor",
        seo_title="Licor",
        meta_description="Licor selecionado",
        slug="licor",
    )
    with (
        patch("catalog_ai.worker.Catalog.product", AsyncMock(return_value=product)),
        patch("catalog_ai.worker.audit_product", AsyncMock()) as model,
    ):
        await worker.process_modular(
            a["account"], created["id"], "seo-test", "synthetic", AsyncMock()
        )
        model.assert_not_awaited()
    report = await services.get_audit(a["accessToken"], created["id"])
    assert report["state"] == "completed"
    seo = report["results"]["products"]["1936"]["analyses"]["catalog_seo"]
    assert seo["data"]["findings"] == []
    assert seo["model"] is None and seo["promptVersion"] is None


async def test_worker_persists_independent_results_and_recovers_without_repeating_modules(actors):
    a, _ = actors
    created = await services.start_audit(
        a["accessToken"], ["539"], uid(), ["inventory_availability", "conversion_funnel"]
    )
    with database(a["account"], a["userId"]) as db:
        job = db.get(Job, created["id"])
        job.state, job.lease_owner = "running", "worker-test"
    collect = AsyncMock(
        side_effect=[
            result("partial", {"type": "inventory_availability", "balances": []}),
            result("unavailable", reason="reporting_source_not_configured"),
        ]
    )
    with (
        patch(
            "catalog_ai.worker.Catalog.product",
            AsyncMock(return_value=Product(id="539", name="Synthetic", skus=[{"id": "42"}])),
        ),
        patch("catalog_ai.worker.NativeSources.collect", collect),
    ):
        await worker.process_modular(
            a["account"], created["id"], "worker-test", "synthetic", AsyncMock()
        )
        await worker.process_modular(
            a["account"], created["id"], "worker-test", "synthetic", AsyncMock()
        )
    assert collect.await_count == 2
    with patch("catalog_ai.source_access.NativeSources.read", AsyncMock(return_value={})):
        report = await services.get_audit(a["accessToken"], created["id"])
    assert report["state"] == "partial"
    sections = report["results"]["products"]["539"]["analyses"]
    assert set(sections) == {"inventory_availability", "conversion_funnel"}
    for section in sections.values():
        AnalysisResult.model_validate(section)
    with database(a["account"], a["userId"]) as db:
        assert len(list(db.scalars(select(Observation)))) == 1
    second = make_session(a["account"], user="second-observer")
    with database(a["account"], second["userId"]) as db:
        assert db.scalar(select(Observation)) is None
    with database(a["account"]) as db:
        assert db.scalar(select(Observation)) is None


async def test_observations_and_schedules_are_private_under_runtime_rls(actors):
    a, _ = actors
    other = make_session(a["account"], user="other-user")
    await collection.configure(a["accessToken"], ["539"], True)
    assert (await collection.configuration(other["accessToken"]))["enabled"] is False
    with database(a["account"], other["userId"]) as db:
        assert db.scalar(select(CollectionSchedule)) is None
    with database(a["account"]) as db:
        assert db.scalar(select(CollectionSchedule)) is None
    with database() as db:
        with pytest.raises(Exception):
            db.execute(text("SELECT * FROM due_collection_accounts()"))


async def test_source_revocation_redacts_previously_saved_data_even_on_export(actors):
    a, _ = actors
    created = await services.start_audit(
        a["accessToken"], ["539"], uid(), ["inventory_availability"]
    )
    with database(a["account"], a["userId"]) as db:
        job = db.get(Job, created["id"])
        job.results = {
            **job.results,
            "products": {
                "539": {
                    "snapshot": {"id": "539", "skus": [{"id": "42"}]},
                    "findings": [],
                    "analyses": {
                        "inventory_availability": result(
                            "completed",
                            {
                                "type": "inventory_availability",
                                "balances": [
                                    {
                                        "skuId": "42",
                                        "warehouseId": "private-warehouse",
                                        "total": 17,
                                        "reserved": 0,
                                        "unlimited": False,
                                    }
                                ],
                            },
                        )
                    },
                }
            },
        }
    with patch(
        "catalog_ai.source_access.NativeSources.read",
        AsyncMock(side_effect=PermissionError("secret")),
    ):
        report = await services.get_audit(a["accessToken"], created["id"])
        exported = await services.export_audit(a["accessToken"], created["id"], "json")
    assert "private-warehouse" not in str(report) + exported
    assert (
        report["results"]["products"]["539"]["analyses"]["inventory_availability"]["status"]
        == "denied"
    )


async def test_scheduler_pauses_for_expired_session(actors):
    a, _ = actors
    await collection.configure(a["accessToken"], ["539"], True)
    from catalog_ai.db import Session

    with database(a["account"], a["userId"]) as db:
        for session in db.scalars(select(Session).where(Session.tenant_id == a["account"])):
            session.absolute_at = now() - timedelta(seconds=1)
    await collection.enqueue_due(worker.database)
    with database(a["account"], a["userId"]) as db:
        assert db.scalar(select(CollectionSchedule)).state == "paused_session_expired"
        assert db.scalar(select(Job)) is None

import os
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from catalog_ai.db import Job, Session, database, now, uid
from catalog_ai.main import create_app
from catalog_ai.security import digest
from catalog_ai.services import get_audit, list_audits

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required"
)


def insert_jobs(actor, count):
    with database(actor["account"], actor.get("userId", "test-user")) as db:
        session = db.scalar(
            select(Session).where(Session.access_hash == digest(actor["accessToken"]))
        )
        stamp = now()
        ids = []
        for index in range(count):
            identifier = uid()
            db.add(
                Job(
                    id=identifier,
                    tenant_id=actor["account"],
                    session_id=session.id,
                    idempotency_key=uid(),
                    request_hash=uid(),
                    product_ids=["123", "456"],
                    state="failed",
                    created_at=stamp,
                    results={
                        "progress": 0.5,
                        "products": {"123": {"snapshot": {"secret": "large-private-snapshot"}}},
                    },
                )
            )
            ids.append(identifier)
        return sorted(ids, reverse=True)


async def test_lightweight_history_has_requested_count_and_stable_cursor_without_snapshots(actors):
    a, b = actors
    ids = insert_jobs(a, 3)
    insert_jobs(b, 1)
    first = await list_audits(a["accessToken"], first=2, summary_only=True)
    assert [row["id"] for row in first["nodes"]] == ids[:2]
    assert first["hasNextPage"]
    for row in first["nodes"]:
        assert row["productCount"] == 2 and row["kind"] == "catalog" and row["state"] == "failed"
        assert row["progress"] == 0.5 and "results" not in row and "productIds" not in row
    second = await list_audits(a["accessToken"], first["endCursor"], first=2, summary_only=True)
    assert [row["id"] for row in second["nodes"]] == ids[2:] and not second["hasNextPage"]
    legacy = await list_audits(a["accessToken"], first=2)
    assert "results" in legacy["nodes"][0]
    details = await get_audit(a["accessToken"], ids[0])
    assert details["productIds"] == ["123", "456"] and details["productCount"] == 2
    assert details["results"]["products"]["123"]["snapshot"]["secret"] == "large-private-snapshot"
    assert all(
        row["account"] == b["account"]
        for row in (await list_audits(b["accessToken"], summary_only=True))["nodes"]
    )


def test_graphql_history_summary_option_remains_authorized_and_backward_compatible(actors):
    a, _ = actors
    insert_jobs(a, 1)
    with (
        patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read"])),
        TestClient(create_app()) as client,
    ):
        query = {"query": "{audits(summaryOnly:true,first:20)}"}
        assert client.post("/graphql", json=query).json().get("errors")
        result = client.post(
            "/graphql", json=query, headers={"Authorization": "Bearer " + a["accessToken"]}
        ).json()
        row = result["data"]["audits"]["nodes"][0]
        assert row["productCount"] == 2 and "results" not in row

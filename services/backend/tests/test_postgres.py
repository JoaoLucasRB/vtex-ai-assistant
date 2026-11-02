import hashlib
import hmac
import json
import os
from datetime import timedelta
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from catalog_ai.config import settings
from catalog_ai.db import Record, Session, Tenant, database, now, uid
from catalog_ai.security import authorize, digest, encrypt, mint, verify_bridge
from catalog_ai.services import cancel_audit, get_audit, start_audit

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to a migrated PostgreSQL test database",
)


def make_session(account, user="test-user"):
    with database() as db:
        if not db.get(Tenant, account):
            db.add(Tenant(id=account, config={}))
            db.flush()
        session = Session(
            id=uid(),
            tenant_id=account,
            user_id=user,
            capabilities=["read", "audit", "review", "write", "admin"],
            vtex_token=encrypt("test-token"),
            absolute_at=now() + timedelta(hours=8),
            verified_at=now(),
            revoked=False,
        )
        result = mint(db, session)
        return result


@pytest.fixture
def actors():
    return make_session("test-" + uid()[:8]), make_session("test-" + uid()[:8])


def test_runtime_roles_do_not_bypass_rls():
    with database() as db:
        assert (
            db.execute(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user")
            ).scalar()
            is False
        )


def test_rls_hides_records_even_without_query_filter(actors):
    a, b = actors
    identifier = uid()
    with database(a["account"], a.get("userId", "test-user")) as db:
        db.add(
            Record(
                id=identifier, tenant_id=a["account"], kind="test", key=uid(), data={"secret": "A"}
            )
        )
    with database(b["account"], b.get("userId", "test-user")) as db:
        assert db.get(Record, identifier) is None
    with database() as db:
        assert db.get(Record, identifier) is None


async def allowed(*args, **kwargs):
    return ["read", "audit", "review", "write", "admin"]


async def test_job_idempotency_and_cross_account_access(actors):
    a, b = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        job = await start_audit(a["accessToken"], ["1"], "test-key")
        assert (await start_audit(a["accessToken"], ["1"], "test-key"))["id"] == job["id"]
        with pytest.raises(HTTPException) as exc:
            await get_audit(b["accessToken"], job["id"])
        assert exc.value.status_code == 404
        with pytest.raises(HTTPException) as exc:
            await start_audit(a["accessToken"], ["2"], "test-key")
        assert exc.value.status_code == 409
        cancel = await cancel_audit(a["accessToken"], job["id"])
        assert cancel["cancelRequested"] and cancel["state"] == "queued"


async def test_revoked_session_is_denied(actors):
    a, _ = actors
    with database() as db:
        row = db.scalar(select(Session).where(Session.access_hash == digest(a["accessToken"])))
        row.revoked = True
    with pytest.raises(HTTPException) as exc:
        await authorize(a["accessToken"])
    assert exc.value.status_code == 401


def test_bridge_replay_is_denied():
    body = json.dumps(
        {
            "account": "hibrido",
            "user": "test-user",
            "token": "test-token",
            "nonce": uid(),
            "timestamp": now().timestamp(),
            "audience": "catalog-ai",
        }
    ).encode()
    signature = hmac.new(settings().bridge_secret.encode(), body, hashlib.sha256).hexdigest()
    verify_bridge(body, signature)
    with pytest.raises(HTTPException) as exc:
        verify_bridge(body, signature)
    assert exc.value.status_code == 401


async def test_pkce_exchange_is_one_use_and_does_not_rotate_admin(actors):
    from fastapi.testclient import TestClient

    from catalog_ai.main import create_app
    from catalog_ai.security import pkce

    a, _ = actors
    verifier = "v" * 43
    with (
        patch("catalog_ai.security.verify_vtex", allowed),
        patch("catalog_ai.integrations.verify_vtex", allowed),
        TestClient(create_app()) as client,
    ):
        code = client.post("/auth/extension/start", json={"challenge": pkce(verifier)}).json()[
            "code"
        ]
        approved = client.post(
            "/auth/extension/approve",
            json={"code": code},
            headers={"Authorization": "Bearer " + a["accessToken"]},
        )
        assert approved.status_code == 200
        bad = client.post("/auth/extension/exchange", json={"code": code, "verifier": "x" * 43})
        assert bad.status_code == 400
        exchanged = client.post(
            "/auth/extension/exchange", json={"code": code, "verifier": verifier}
        )
        assert exchanged.status_code == 200
        assert exchanged.json()["accessToken"] != a["accessToken"]
        assert (
            client.post(
                "/auth/extension/exchange", json={"code": code, "verifier": verifier}
            ).status_code
            == 400
        )
    assert (await authorize(a["accessToken"])).tenant_id == a["account"]


async def test_graphql_mcp_a2a_require_auth():
    from fastapi.testclient import TestClient

    from catalog_ai.main import create_app

    with TestClient(create_app()) as client:
        assert client.post("/mcp/", json={}).status_code == 401
        assert client.post("/a2a/", json={}).status_code == 401
        result = client.post("/graphql", json={"query": "{session}"}).json()
        assert result.get("errors")


async def test_websocket_subscription_uses_authenticated_tenant(actors):
    from fastapi.testclient import TestClient

    from catalog_ai.main import create_app

    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        job = await start_audit(a["accessToken"], ["1"], uid())
    with TestClient(create_app()) as client:
        with client.websocket_connect("/graphql", subprotocols=["graphql-transport-ws"]) as ws:
            ws.send_json(
                {
                    "type": "connection_init",
                    "payload": {"Authorization": "Bearer " + a["accessToken"]},
                }
            )
            assert ws.receive_json()["type"] == "connection_ack"
            ws.send_json(
                {
                    "id": "1",
                    "type": "subscribe",
                    "payload": {
                        "query": "subscription($id:String!){auditProgress(id:$id)}",
                        "variables": {"id": job["id"]},
                    },
                }
            )
            result = ws.receive_json()
            assert result["type"] == "next"
            assert result["payload"]["data"]["auditProgress"]["account"] == a["account"]
            ws.send_json({"id": "1", "type": "complete"})


async def test_account_deletion_revokes_sessions_and_schedules_cleanup(actors):
    from catalog_ai.services import request_deletion

    a, _ = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        result = await request_deletion(a["accessToken"], a["account"])
    assert result["state"] == "scheduled"
    with pytest.raises(HTTPException) as exc:
        await authorize(a["accessToken"])
    assert exc.value.status_code == 401


async def test_budget_settings_require_admin_and_persist_per_account(actors):
    from catalog_ai.services import configuration, save_settings

    a, b = actors
    with patch("catalog_ai.security.verify_vtex", allowed):
        await save_settings(
            a["accessToken"], {"monthly_tokens": 1234, "max_products": 5, "retention_days": 30}
        )
    assert (await configuration(a["accessToken"]))["settings"]["monthly_tokens"] == 1234
    assert "monthly_tokens" not in (await configuration(b["accessToken"]))["settings"]

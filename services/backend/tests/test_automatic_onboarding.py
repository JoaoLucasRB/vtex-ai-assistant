import json
import os
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from catalog_ai.config import settings
from catalog_ai.db import Job, Session, Tenant, database, uid
from catalog_ai.main import create_app
from catalog_ai.security import authorize, digest, pkce
from catalog_ai.services import export_audit, get_audit, review, start_audit

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required"
)


def transport(account, denied=False):
    def respond(request):
        assert "X-VTEX-API-AppKey" not in request.headers
        if request.url.path.endswith("/validate"):
            return httpx.Response(
                200,
                json={
                    "authStatus": "Success",
                    "id": "new-verified-user",
                    "account": account,
                    "audience": "admin",
                    "tokenType": "user",
                },
            )
        return httpx.Response(403 if denied else 200, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


async def test_unconfigured_tenant_onboards_reviews_exports_and_remains_isolated(actors):
    account = "new-" + uid()[:8]
    with database() as db:
        assert db.get(Tenant, account) is None
    with (
        patch.object(settings(), "vtex_credentials_json", "{}"),
        TestClient(create_app()) as client,
    ):
        flow = client.post(
            "/auth/extension/cookie/start",
            json={
                "account": account,
                "challenge": pkce("v" * 43),
            },
        ).json()
        with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=transport(account)):
            response = client.post(
                "/auth/extension/cookie/complete",
                json={
                    "code": flow["code"],
                    "verifier": "v" * 43,
                    "token": "synthetic-vtex-token",
                },
            )
        assert response.status_code == 200
        session = response.json()
        assert session["capabilities"] == ["read", "audit", "review"]
        assert session["userId"] == "new-verified-user"
        with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=transport(account)):
            job = await start_audit(session["accessToken"], ["539"], uid())
        with database(account, "new-verified-user") as db:
            row = db.get(Job, job["id"])
            row.state = "completed"
            row.results = {
                "products": {
                    "539": {
                        "findings": [
                            {
                                "id": "finding",
                                "product_id": "539",
                                "rule": "test-rule",
                                "field": "name",
                                "suggestion": "=safe",
                                "evidence": {},
                            }
                        ]
                    }
                }
            }
        with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=transport(account)):
            assert (await review(session["accessToken"], job["id"], "finding", "approved"))[
                "decision"
            ] == "approved"
        with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=transport(account)):
            assert (
                len(json.loads(await export_audit(session["accessToken"], job["id"], "json"))) == 1
            )
        with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=transport(account)):
            assert "'=safe" in await export_audit(session["accessToken"], job["id"], "csv")
        for capability in ("admin", "write"):
            with patch(
                "catalog_ai.integrations.httpx.AsyncClient", return_value=transport(account)
            ):
                with pytest.raises(HTTPException) as exc:
                    await authorize(session["accessToken"], capability, sensitive=True)
                assert exc.value.status_code == 403
        with pytest.raises(HTTPException) as exc:
            await get_audit(actors[1]["accessToken"], job["id"])
        assert exc.value.status_code == 404
        with patch(
            "catalog_ai.integrations.httpx.AsyncClient",
            return_value=transport(account, denied=True),
        ):
            with pytest.raises(HTTPException) as exc:
                await start_audit(session["accessToken"], ["540"], uid())
            assert exc.value.status_code == 403


async def test_legacy_read_only_session_gains_standard_access_on_status_and_refresh(actors):
    session = actors[0]
    with database() as db:
        row = db.scalar(
            select(Session).where(Session.access_hash == digest(session["accessToken"]))
        )
        row.capabilities = ["read"]
        row.user_id = "new-verified-user"
    with (
        patch.object(settings(), "vtex_credentials_json", "{}"),
        TestClient(create_app()) as client,
    ):
        with patch(
            "catalog_ai.integrations.httpx.AsyncClient", return_value=transport(session["account"])
        ):
            response = client.post(
                "/auth/session", headers={"Authorization": "Bearer " + session["accessToken"]}
            )
            assert response.json()["capabilities"] == ["read", "audit", "review"]
        with patch(
            "catalog_ai.integrations.httpx.AsyncClient", return_value=transport(session["account"])
        ):
            response = client.post("/auth/refresh", json={"refresh_token": session["refreshToken"]})
            assert response.status_code == 200
            assert response.json()["capabilities"] == ["read", "audit", "review"]


def test_concurrent_verified_sessions_provision_one_tenant_without_resetting_configuration():
    from concurrent.futures import ThreadPoolExecutor

    from catalog_ai.security import persist_session

    account = "new-" + uid()[:8]

    def connect():
        with database() as db:
            return persist_session(
                db, account, "verified-user", "synthetic-token", ["read", "audit", "review"]
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: connect(), range(2)))
    assert results[0]["accessToken"] != results[1]["accessToken"]
    with database() as db:
        db.get(Tenant, account).config = {"max_products": 7}
    connect()
    with database() as db:
        assert db.get(Tenant, account).config == {"max_products": 7}


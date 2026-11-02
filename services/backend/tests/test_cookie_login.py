import asyncio
import os
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from catalog_ai.db import LinkCode, Session, database, now
from catalog_ai.extension_auth import complete_cookie_login, start_cookie_login
from catalog_ai.main import create_app
from catalog_ai.security import decrypt, digest, pkce

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required"
)
TOKEN = "synthetic-vtex-cookie-secret"


@pytest.fixture
def client():
    with TestClient(create_app()) as value:
        yield value


def start(client, account):
    r = client.post(
        "/auth/extension/cookie/start", json={"account": account, "challenge": pkce("v" * 43)}
    )
    assert r.status_code == 200
    assert r.json()["expiresIn"] == 600
    return {"code": r.json()["code"], "verifier": "v" * 43, "token": TOKEN}


def test_cookie_session_uses_server_verified_identity_and_encryption(client, actors, caplog):
    a, _ = actors
    body = start(client, a["account"])
    with patch(
        "catalog_ai.extension_auth.identify_vtex",
        AsyncMock(return_value=("verified-user", ["read", "audit"])),
    ) as identify:
        result = client.post("/auth/extension/cookie/complete", json=body)
    assert result.status_code == 200
    assert result.json()["userId"] == "verified-user"
    assert result.json()["account"] == a["account"]
    assert TOKEN not in result.text and TOKEN not in caplog.text
    identify.assert_awaited_once_with(a["account"], TOKEN)
    with database() as db:
        row = db.scalar(
            select(Session).where(Session.access_hash == digest(result.json()["accessToken"]))
        )
        assert row.vtex_token != TOKEN and decrypt(row.vtex_token) == TOKEN
    assert client.post("/auth/extension/cookie/complete", json=body).status_code == 400


@pytest.mark.parametrize("mode", ["pkce", "expired", "cancelled", "legacy"])
def test_attempt_rejection_precedes_external_validation(client, actors, mode):
    a, _ = actors
    body = start(client, a["account"])
    if mode == "pkce":
        body["verifier"] = "x" * 43
    elif mode == "cancelled":
        assert (
            client.post(
                "/auth/extension/cancel", json={"code": body["code"], "verifier": body["verifier"]}
            ).status_code
            == 200
        )
    else:
        with database() as db:
            attempt = db.get(LinkCode, digest(body["code"]))
            if mode == "expired":
                attempt.expires_at = now() - timedelta(seconds=1)
            else:
                attempt.flow = "admin"
    with patch("catalog_ai.extension_auth.identify_vtex", AsyncMock()) as identify:
        assert client.post("/auth/extension/cookie/complete", json=body).status_code == 400
        identify.assert_not_called()


def test_legacy_endpoints_cannot_exchange_cookie_attempts(client, actors):
    a, _ = actors
    body = start(client, a["account"])
    auth = {"Authorization": "Bearer " + a["accessToken"]}
    with patch("catalog_ai.security.verify_vtex", AsyncMock(return_value=["read"])):
        for route in ["approve", "complete", "exchange"]:
            r = client.post(
                "/auth/extension/" + route, json={**body, "handoff": "g" * 43}, headers=auth
            )
            assert r.status_code == 400


@pytest.mark.parametrize("status", [401, 403, 503])
def test_invalid_identity_permissions_and_network_fail_closed(client, actors, status):
    a, _ = actors
    body = start(client, a["account"])
    error = (
        httpx.ConnectError("synthetic network error")
        if status == 503
        else HTTPException(status, "Não autorizado")
    )
    with patch("catalog_ai.extension_auth.identify_vtex", AsyncMock(side_effect=error)):
        r = client.post("/auth/extension/cookie/complete", json=body)
    assert r.status_code == status and TOKEN not in r.text


def test_auth_validation_errors_never_echo_credentials(client, actors):
    a, _ = actors
    body = start(client, a["account"])
    for extra in [
        {"verifier": TOKEN},
        {"token": TOKEN * 1000},
        {"user": TOKEN},
        {"account": TOKEN},
    ]:
        r = client.post("/auth/extension/cookie/complete", json={**body, **extra})
        assert r.status_code == 422 and TOKEN not in r.text


async def test_concurrent_completion_mints_only_one_session(actors):
    a, _ = actors
    code = start_cookie_login(a["account"], pkce("v" * 43))["code"]
    arrived = 0
    both = asyncio.Event()

    async def identity(*args):
        nonlocal arrived
        arrived += 1
        if arrived == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 5)
        return "verified-concurrent", ["read"]

    with patch("catalog_ai.extension_auth.identify_vtex", identity):
        results = await asyncio.gather(
            complete_cookie_login(code, "v" * 43, TOKEN),
            complete_cookie_login(code, "v" * 43, TOKEN),
            return_exceptions=True,
        )
    assert sum(isinstance(r, dict) for r in results) == 1
    assert sum(isinstance(r, HTTPException) for r in results) == 1
    with database() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Session)
                .where(Session.tenant_id == a["account"], Session.user_id == "verified-concurrent")
            )
            == 1
        )


@pytest.mark.parametrize("mode", ["cancelled", "expired"])
async def test_attempt_is_rechecked_after_external_validation(actors, mode):
    a, _ = actors
    code = start_cookie_login(a["account"], pkce("v" * 43))["code"]

    async def identity(*args):
        with database() as db:
            row = db.get(LinkCode, digest(code))
            if mode == "cancelled":
                row.consumed = True
            else:
                row.expires_at = now() - timedelta(seconds=1)
        return "must-not-get-session", ["read"]

    with patch("catalog_ai.extension_auth.identify_vtex", identity):
        with pytest.raises(HTTPException) as error:
            await complete_cookie_login(code, "v" * 43, TOKEN)
        assert error.value.status_code == 400
    with database() as db:
        assert not db.scalar(
            select(Session).where(
                Session.tenant_id == a["account"], Session.user_id == "must-not-get-session"
            )
        )

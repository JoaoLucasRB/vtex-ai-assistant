import os
from datetime import timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from catalog_ai.db import LinkCode, Session, database, now
from catalog_ai.main import create_app
from catalog_ai.security import digest, pkce

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL required"
)


async def allowed(*args, **kwargs):
    return ["read", "audit"]


@pytest.fixture
def client():
    with (
        patch("catalog_ai.security.verify_vtex", allowed),
        patch("catalog_ai.integrations.verify_vtex", allowed),
        TestClient(create_app()) as value,
    ):
        yield value


def begin(client, account):
    response = client.post(
        "/auth/extension/start", json={"challenge": pkce("v" * 43), "account": account}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["expiresIn"] == 600
    return result


def test_automatic_login_requires_handoff_and_matching_account(client, actors):
    a, b = actors
    flow = begin(client, a["account"])
    auth = {"Authorization": "Bearer " + a["accessToken"]}
    body = {"code": flow["code"], "handoff": flow["handoff"]}
    assert (
        client.post(
            "/auth/extension/approve", json={"code": flow["code"]}, headers=auth
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/auth/extension/complete", json={"code": flow["code"]}, headers=auth
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/auth/extension/complete", json={**body, "handoff": "x" * 43}, headers=auth
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/auth/extension/complete",
            json=body,
            headers={"Authorization": "Bearer " + b["accessToken"]},
        ).status_code
        == 403
    )
    exchange = {"code": flow["code"], "verifier": "v" * 43}
    assert client.post("/auth/extension/exchange", json=exchange).status_code == 409
    assert client.post("/auth/extension/complete", json=body, headers=auth).status_code == 200
    assert (
        client.post("/auth/extension/exchange", json={**exchange, "verifier": "x" * 43}).status_code
        == 400
    )
    result = client.post("/auth/extension/exchange", json=exchange)
    assert result.status_code == 200
    assert result.json()["account"] == a["account"]
    assert result.json()["accessToken"] != a["accessToken"]
    assert client.post("/auth/extension/exchange", json=exchange).status_code == 400
    assert client.post("/auth/extension/complete", json=body, headers=auth).status_code == 400


@pytest.mark.parametrize("mode", ["expired", "cancelled", "revoked"])
def test_unusable_attempts_cannot_complete(client, actors, mode):
    a, _ = actors
    flow = begin(client, a["account"])
    body = {"code": flow["code"], "handoff": flow["handoff"]}
    if mode == "cancelled":
        assert (
            client.post(
                "/auth/extension/cancel", json={"code": flow["code"], "verifier": "x" * 43}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/auth/extension/cancel", json={"code": flow["code"], "verifier": "v" * 43}
            ).status_code
            == 200
        )
    else:
        with database() as db:
            if mode == "expired":
                row = db.get(LinkCode, digest(flow["code"]))
                row.expires_at = now() - timedelta(seconds=1)
            else:
                row = db.scalar(
                    select(Session).where(Session.access_hash == digest(a["accessToken"]))
                )
                row.revoked = True
    result = client.post(
        "/auth/extension/complete",
        json=body,
        headers={"Authorization": "Bearer " + a["accessToken"]},
    )
    assert result.status_code in (400, 401)


def test_session_status_revalidates_and_revoked_permissions_fail_closed(client, actors):
    a, _ = actors
    auth = {"Authorization": "Bearer " + a["accessToken"]}
    assert client.post("/auth/session", headers=auth).json() == {
        "account": a["account"],
        "userId": a["userId"],
        "capabilities": ["read", "audit"],
    }

    async def revoked(*args, **kwargs):
        return []

    with patch("catalog_ai.security.verify_vtex", revoked):
        assert client.post("/auth/session", headers=auth).status_code == 403

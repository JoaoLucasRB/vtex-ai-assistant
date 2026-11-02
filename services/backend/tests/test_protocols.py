import json
import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from test_postgres import allowed

from catalog_ai.main import create_app

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="PostgreSQL test database required"
)


async def test_mcp_tools_call_shared_services_and_do_not_expose_writes(actors):
    a, _ = actors
    headers = {
        "Authorization": "Bearer " + a["accessToken"],
        "Accept": "application/json, text/event-stream",
    }
    with (
        patch("catalog_ai.security.verify_vtex", allowed),
        TestClient(create_app(), base_url="http://localhost:8000") as client,
    ):
        initialized = client.post(
            "/mcp/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
        )
        assert initialized.status_code == 200
        listed = client.post(
            "/mcp/",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ).json()
        names = {tool["name"] for tool in listed["result"]["tools"]}
        assert names == {"read_product", "start_audit", "audit_status", "analysis_availability"}
        result = client.post(
            "/mcp/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "start_audit",
                    "arguments": {"product_ids": ["1"], "idempotency_key": "mcp-test"},
                },
            },
        ).json()
        assert not result["result"].get("isError")
        structured = result["result"].get("structuredContent") or json.loads(
            result["result"]["content"][0]["text"]
        )
        assert structured["account"] == a["account"]


async def test_a2a_task_is_persisted_and_hidden_from_other_account(actors):
    a, b = actors
    headers = {"Authorization": "Bearer " + a["accessToken"]}
    request = {
        "jsonrpc": "2.0",
        "id": "one",
        "method": "message/send",
        "params": {
            "message": {
                "messageId": "msg-1",
                "role": "user",
                "parts": [
                    {"kind": "text", "text": '{"productIds":["1"],"idempotencyKey":"a2a-test"}'}
                ],
            }
        },
    }
    with (
        patch("catalog_ai.security.verify_vtex", allowed),
        TestClient(create_app(), base_url="http://localhost:8000") as client,
    ):
        response = client.post("/a2a/", headers=headers, json=request)
        assert response.status_code == 200
        result = response.json()
        assert "error" not in result, result
        task = result["result"]
        assert task["metadata"]["auditId"]
        query = {"jsonrpc": "2.0", "id": "two", "method": "tasks/get", "params": {"id": task["id"]}}
        own = client.post("/a2a/", headers=headers, json=query).json()
        assert own["result"]["artifacts"][0]["parts"][0]["data"]["account"] == a["account"]
        other = client.post(
            "/a2a/", headers={"Authorization": "Bearer " + b["accessToken"]}, json=query
        ).json()
        assert "error" in other

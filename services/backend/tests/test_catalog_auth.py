import json
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException

from catalog_ai.config import settings
from catalog_ai.integrations import Catalog, identify_vtex, verify_vtex


def test_background_defaults_to_user_token_without_integration_credentials():
    with patch.object(settings(), "vtex_credentials_json", "{}"):
        assert Catalog.for_background("hibrido", "user-token").headers() == {
            "VtexIdclientAutCookie": "user-token"
        }


def test_configured_app_keys_do_not_override_default_user_mode():
    config = {"hibrido": {"app_key": "integration-key", "app_token": "integration-token"}}
    with patch.object(settings(), "vtex_credentials_json", json.dumps(config)):
        assert Catalog.for_background("hibrido", "user-token").headers() == {
            "VtexIdclientAutCookie": "user-token"
        }


def test_background_integration_is_explicit_and_account_scoped():
    config = {
        "hibrido": {
            "background_auth": "integration",
            "app_key": "integration-key",
            "app_token": "integration-token",
        }
    }
    with patch.object(settings(), "vtex_credentials_json", json.dumps(config)):
        assert Catalog.for_background("hibrido", "user-token").headers() == {
            "X-VTEX-API-AppKey": "integration-key",
            "X-VTEX-API-AppToken": "integration-token",
        }
        assert Catalog.for_background("another", "other-user-token").headers() == {
            "VtexIdclientAutCookie": "other-user-token"
        }
        # Interactive operations always use the supplied user token.
        assert Catalog("hibrido", "user-token").headers() == {"VtexIdclientAutCookie": "user-token"}


@pytest.mark.parametrize(
    "config",
    [
        {"background_auth": "integration", "app_key": "key-only"},
        {"background_auth": "unknown"},
    ],
)
def test_invalid_explicit_configuration_fails_closed(config):
    with patch.object(settings(), "vtex_credentials_json", json.dumps({"hibrido": config})):
        with pytest.raises(HTTPException) as error:
            Catalog.for_background("hibrido", "user-token")
        assert error.value.status_code == 503


async def test_login_checks_user_identity_and_permissions_without_app_credentials():
    calls = []

    def respond(request):
        calls.append(request)
        if request.url.path.endswith("/credential/validate"):
            assert request.method == "POST"
            assert json.loads(request.content) == {"token": "user-token"}
            return httpx.Response(
                200,
                json={
                    "authStatus": "Success",
                    "id": "user-1",
                    "account": "hibrido",
                    "audience": "admin",
                    "tokenType": "user",
                },
            )
        return httpx.Response(200, json={"data": {}})

    config = {"hibrido": {"user_capabilities": {"user-1": ["audit"]}}}
    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    with (
        patch.object(settings(), "vtex_credentials_json", json.dumps(config)),
        patch("catalog_ai.integrations.httpx.AsyncClient", return_value=client),
    ):
        assert await verify_vtex("hibrido", "user-token", "user-1") == ["read", "audit", "review"]
    assert len(calls) == 2
    assert calls[1].headers["VtexIdclientAutCookie"] == "user-token"
    assert all("user-token" not in str(r.url) for r in calls)
    assert all("X-VTEX-API-AppKey" not in r.headers for r in calls)


@pytest.mark.parametrize(
    "override",
    [{}, {"account": "another"}, {"audience": "webstore"}, {"tokenType": "appkey"}, {"id": ""}],
)
async def test_cookie_identity_is_derived_from_vtex_and_rejects_wrong_scope(override):
    identity = {
        "authStatus": "Success",
        "id": "verified-user",
        "account": "hibrido",
        "audience": "admin",
        "tokenType": "user",
        **override,
    }

    def respond(request):
        assert "X-VTEX-API-AppKey" not in request.headers
        return httpx.Response(200, json=identity if request.url.path.endswith("/validate") else {})

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=client):
        if override:
            with pytest.raises(HTTPException):
                await identify_vtex("hibrido", "cookie-token")
        else:
            user, caps = await identify_vtex("hibrido", "cookie-token")
            assert user == "verified-user" and "read" in caps


async def test_rejected_user_request_never_retries_with_integration_credentials():
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(403)

    config = {"hibrido": {"app_key": "integration-key", "app_token": "integration-token"}}
    with patch.object(settings(), "vtex_credentials_json", json.dumps(config)):
        catalog = Catalog.for_background("hibrido", "user-token")
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=client):
            with pytest.raises(httpx.HTTPStatusError):
                await catalog.raw("123")
    assert len(calls) == 1
    assert calls[0].headers["VtexIdclientAutCookie"] == "user-token"
    assert "X-VTEX-API-AppKey" not in calls[0].headers


@pytest.mark.parametrize(
    "identity",
    [
        None,
        {},
        {"authStatus": "WrongCredentials"},
        {
            "authStatus": "Success",
            "id": "someone-else",
            "account": "hibrido",
            "audience": "admin",
            "tokenType": "user",
        },
        {
            "authStatus": "Success",
            "id": "user-1",
            "account": "another",
            "audience": "admin",
            "tokenType": "user",
        },
        {
            "authStatus": "Success",
            "id": "user-1",
            "account": "hibrido",
            "audience": "webstore",
            "tokenType": "user",
        },
        {
            "authStatus": "Success",
            "id": "user-1",
            "account": "hibrido",
            "audience": "admin",
            "tokenType": "appkey",
        },
    ],
)
async def test_validation_rejects_unconfirmed_or_wrong_scope_before_catalog_access(identity):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            200, content=json.dumps(identity), headers={"Content-Type": "application/json"}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    with patch("catalog_ai.integrations.httpx.AsyncClient", return_value=client):
        with pytest.raises(HTTPException) as error:
            await verify_vtex("hibrido", "user-token", "user-1")
    assert error.value.status_code == 401
    assert len(calls) == 1


@pytest.mark.parametrize(
    "grants", [[], ["admin"], ["write"], ["admin", "write", "admin", "unknown"]]
)
def test_standard_policy_does_not_require_configuration_or_promote_privileges(grants):
    from catalog_ai.integrations import verified_capabilities

    config = {"configured": {"user_capabilities": {"user": grants}}}
    with patch.object(settings(), "vtex_credentials_json", json.dumps(config)):
        assert verified_capabilities("new-account", "user") == ["read", "audit", "review"]
        assert verified_capabilities("configured", "another-user") == ["read", "audit", "review"]
        assert verified_capabilities("configured", "user") == ["read", "audit", "review"] + [
            c for c in ("admin", "write") if c in grants
        ]


async def test_verified_new_account_gets_standard_access_but_catalog_denial_fails_closed():
    for status in (200, 403):
        calls = []

        def respond(request):
            calls.append(request)
            if request.url.path.endswith("/validate"):
                return httpx.Response(
                    200,
                    json={
                        "authStatus": "Success",
                        "id": "new-user",
                        "account": "new-account",
                        "audience": "admin",
                        "tokenType": "user",
                    },
                )
            return httpx.Response(status, json={})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with (
            patch.object(settings(), "vtex_credentials_json", "{}"),
            patch("catalog_ai.integrations.httpx.AsyncClient", return_value=client),
        ):
            if status == 200:
                assert await identify_vtex("new-account", "synthetic-token") == (
                    "new-user",
                    ["read", "audit", "review"],
                )
            else:
                with pytest.raises(HTTPException, match="Acesso ao catálogo negado"):
                    await identify_vtex("new-account", "synthetic-token")
        assert len(calls) == 2

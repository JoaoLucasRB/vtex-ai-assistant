import json
import re
from urllib.parse import quote

import httpx
from fastapi import HTTPException

from catalog_ai.config import settings
from catalog_ai.diagnostics import Operation, external_call, provider_id
from catalog_ai.domain import Product

ACCOUNT = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def verified_capabilities(account: str, user: str) -> list[str]:
    """Application grants only after server-verified Admin identity and catalog access."""
    config = json.loads(settings().vtex_credentials_json).get(account, {})
    grants = config.get("user_capabilities", {}).get(user, [])
    return ["read", "audit", "review"] + [c for c in ("admin", "write") if c in grants]


def account_name(account: str) -> str:
    if not ACCOUNT.fullmatch(account):
        raise HTTPException(400, "Conta inválida")
    return account


async def identify_vtex(
    account: str, token: str, expected_user: str | None = None
) -> tuple[str, list[str]]:
    account_name(account)
    async with httpx.AsyncClient(timeout=15) as client:
        host = f"https://{account}.vtexcommercestable.com.br"
        headers = {"VtexIdclientAutCookie": token}
        async with external_call("vtex", "identity_validate") as meta:
            response = await client.post(
                host + "/api/vtexid/credential/validate", json={"token": token}
            )
            meta.update(
                http_status=response.status_code,
                provider_request_id=provider_id(response.headers.get("x-request-id")),
            )
        if response.status_code != 200:
            raise HTTPException(401, "Identidade VTEX não verificável")
        try:
            identity = response.json()
        except ValueError:
            raise HTTPException(401, "Identidade VTEX não verificável") from None
        if (
            not isinstance(identity, dict)
            or identity.get("authStatus") != "Success"
            or not isinstance(identity.get("id"), str)
            or not identity.get("id")
            or (expected_user is not None and identity.get("id") != expected_user)
            or identity.get("account") != account
            or identity.get("audience") != "admin"
            or identity.get("tokenType") != "user"
        ):
            raise HTTPException(401, "Identidade VTEX divergente")
        # Probe with the actual user token; an app credential cannot grant catalog access.
        async with external_call("vtex", "catalog_probe") as meta:
            response = await client.get(
                host + "/api/catalog_system/pvt/products/GetProductAndSkuIds",
                params={"_from": 1, "_to": 1},
                headers=headers,
            )
            meta.update(
                http_status=response.status_code,
                provider_request_id=provider_id(response.headers.get("x-request-id")),
            )
        if response.status_code != 200:
            raise HTTPException(403, "Acesso ao catálogo negado pela VTEX")
    user = identity["id"]
    return user, verified_capabilities(account, user)


async def verify_vtex(account: str, token: str, user: str) -> list[str]:
    if not user:
        raise HTTPException(401, "Identidade VTEX não verificável")
    _, capabilities = await identify_vtex(account, token, user)
    return capabilities


class Catalog:
    def __init__(self, tenant: str, user_token: str | None = None):
        self.tenant = account_name(tenant)
        self.user_token = user_token
        self.config = json.loads(settings().vtex_credentials_json).get(tenant, {})

    @classmethod
    def for_background(cls, tenant: str, user_token: str) -> "Catalog":
        """Select credentials only after the worker verifies the requesting user.

        Integration credentials require explicit server-side opt-in. A rejected
        user token must never trigger a retry with more privileged credentials.
        """
        catalog = cls(tenant, user_token)
        mode = catalog.config.get("background_auth", "user")
        if mode not in ("user", "integration"):
            raise HTTPException(503, "Modo de autenticação do worker inválido")
        if not user_token:
            raise HTTPException(401, "Token do usuário obrigatório")
        if mode == "integration":
            catalog.user_token = None
            catalog.headers()  # Fail before fetching if the configured pair is incomplete.
        return catalog

    def headers(self) -> dict[str, str]:
        if self.user_token:
            return {"VtexIdclientAutCookie": self.user_token}
        if not self.config.get("app_key") or not self.config.get("app_token"):
            raise HTTPException(503, "Credenciais de integração não configuradas")
        return {
            "X-VTEX-API-AppKey": self.config["app_key"],
            "X-VTEX-API-AppToken": self.config["app_token"],
        }

    async def request(self, method: str, route: str, **kwargs):
        operation: Operation = (
            "catalog_write"
            if method != "GET"
            else "specifications_read"
            if "specification" in route
            else "sku_read"
            if "stockkeepingunit" in route
            else "product_read"
            if "/product/" in route
            else "categories_read"
            if "category" in route
            else "catalog_other"
        )
        async with (
            external_call("vtex", operation) as meta,
            httpx.AsyncClient(timeout=30) as client,
        ):
            response = await client.request(
                method,
                f"https://{self.tenant}.vtexcommercestable.com.br" + route,
                headers=self.headers(),
                **kwargs,
            )
            response.raise_for_status()
            meta.update(
                http_status=response.status_code,
                provider_request_id=provider_id(response.headers.get("x-request-id")),
            )
            return response.json() if response.content else None

    async def raw(self, product_id: str):
        if not product_id.isdigit():
            raise HTTPException(400, "Identificador de produto inválido")
        return await self.request("GET", "/api/catalog/pvt/product/" + product_id)

    async def product(self, product_id: str) -> Product:
        raw = await self.raw(product_id)
        specs = await self.request(
            "GET", f"/api/catalog_system/pvt/products/{product_id}/specification"
        )
        ids = await self.request(
            "GET", f"/api/catalog_system/pvt/sku/stockkeepingunitByProductId/{product_id}"
        )
        skus = []
        for entry in ids or []:
            sku_id = entry.get("Id") if isinstance(entry, dict) else entry
            if sku_id is None or not str(sku_id).isdigit():
                raise ValueError("Resposta VTEX contém identificador de SKU inválido")
            sku = await self.request("GET", "/api/catalog/pvt/stockkeepingunit/" + str(sku_id))
            gtins = await self.request("GET", f"/api/catalog/pvt/stockkeepingunit/{sku_id}/ean")
            sku_specs = await self.request(
                "GET", f"/api/catalog/pvt/stockkeepingunit/{sku_id}/specification"
            )
            skus.append(
                {
                    "id": str(sku_id),
                    "name": sku.get("Name", ""),
                    "gtins": gtins or [],
                    "specifications": sku_specs or [],
                }
            )
        brand = await self.request("GET", "/api/catalog/pvt/brand/" + str(raw["BrandId"]))
        return Product(
            id=product_id,
            name=raw.get("Name") or "",
            description=raw.get("Description") or "",
            category_id=str(raw["CategoryId"]),
            brand=brand.get("Name") or "",
            seo_title=raw.get("Title") or "",
            meta_description=raw.get("MetaTagDescription") or "",
            slug=raw.get("LinkId") or "",
            specifications={
                str(s["Name"]): " | ".join(map(str, s.get("Value", []))) for s in specs or []
            },
            skus=skus,
        )

    async def categories(self):
        return await self.request("GET", "/api/catalog_system/pub/category/tree/3")

    async def permission(self, user: str, resource: str) -> bool:
        # Exact resource must be configured after validating the pilot's License Manager.
        if not resource or not self.user_token:
            return False
        result = await self.request(
            "GET",
            f"/api/license-manager/pvt/accounts/{self.tenant}/logins/{quote(user, safe='')}/granted",
            params={"resource": resource},
        )
        return isinstance(result, dict) and result.get("granted") is True

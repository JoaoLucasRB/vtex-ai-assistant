import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime

import strawberry
from fastapi import HTTPException
from strawberry.fastapi import GraphQLRouter
from strawberry.scalars import JSON
from strawberry.types import Info

from catalog_ai import collection, diagnostic_service, services, writeback
from catalog_ai.diagnostics import classify, emit
from catalog_ai.integrations import Catalog
from catalog_ai.security import authorize, bearer, decrypt


def token(info: Info) -> str:
    request = info.context.get("request")
    header = request.headers.get("authorization") if request else None
    if not header:
        header = (info.context.get("connection_params") or {}).get("Authorization")
    return bearer(header)


@strawberry.type
class Query:
    @strawberry.field
    async def collection_schedule(self, info: Info) -> JSON:
        return await collection.configuration(token(info))

    @strawberry.field
    async def analysis_availability(self, info: Info) -> JSON:
        return await services.analysis_availability(token(info))

    @strawberry.field
    async def diagnostic_events(
        self,
        info: Info,
        audit_id: str | None = None,
        product_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        severity: str | None = None,
        error_code: str | None = None,
        after: str | None = None,
        first: int = 50,
    ) -> JSON:
        return await diagnostic_service.diagnostic_events(
            token(info),
            audit_id=audit_id,
            product_id=product_id,
            since=since,
            until=until,
            severity=severity,
            error_code=error_code,
            after=after,
            first=first,
        )

    @strawberry.field
    async def session(self, info: Info) -> JSON:
        actor = await authorize(token(info))
        return {
            "account": actor.tenant_id,
            "userId": actor.user_id,
            "capabilities": actor.capabilities,
        }

    @strawberry.field
    async def product(self, info: Info, id: str) -> JSON:
        return await services.product(token(info), id)

    @strawberry.field
    async def audits(
        self, info: Info, after: str | None = None, first: int = 20, summary_only: bool = False
    ) -> JSON:
        return await services.list_audits(token(info), after, first, summary_only)

    @strawberry.field
    async def audit(self, info: Info, id: str) -> JSON:
        return await services.get_audit(token(info), id)

    @strawberry.field
    async def configuration(self, info: Info) -> JSON:
        return await services.configuration(token(info))

    @strawberry.field
    async def categories(self, info: Info) -> JSON:
        actor = await authorize(token(info), "admin", sensitive=True)
        return await Catalog(actor.tenant_id, decrypt(actor.vtex_token)).categories()

    @strawberry.field
    async def reviews(self, info: Info, audit_id: str) -> JSON:
        return await services.reviews(token(info), audit_id)

    @strawberry.field
    async def conversations(self, info: Info) -> JSON:
        return await services.conversations(token(info))


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def configure_collection(
        self, info: Info, product_ids: list[str], enabled: bool, parameters: JSON | None = None
    ) -> JSON:
        return await collection.configure(token(info), product_ids, enabled, parameters)

    @strawberry.mutation
    async def start_audit(
        self,
        info: Info,
        product_ids: list[str],
        idempotency_key: str,
        analyses: list[str] | None = None,
        parameters: JSON | None = None,
    ) -> JSON:
        return await services.start_audit(
            token(info), product_ids, idempotency_key, analyses, parameters
        )

    @strawberry.mutation
    async def cancel_audit(self, info: Info, id: str) -> JSON:
        return await services.cancel_audit(token(info), id)

    @strawberry.mutation
    async def review(
        self, info: Info, audit_id: str, finding_id: str, decision: str, adjusted: str | None = None
    ) -> JSON:
        return await services.review(token(info), audit_id, finding_id, decision, adjusted)

    @strawberry.mutation
    async def export_audit(self, info: Info, id: str, format: str) -> str:
        return await services.export_audit(token(info), id, format)

    @strawberry.mutation
    async def save_profile(self, info: Info, profile: JSON) -> JSON:
        return await services.save_profile(token(info), profile)

    @strawberry.mutation
    async def send_message(
        self, info: Info, message: str, client_message_id: str | None = None
    ) -> JSON:
        return await services.chat(token(info), message, client_message_id)

    @strawberry.mutation
    async def save_settings(self, info: Info, settings: JSON) -> JSON:
        return await services.save_settings(token(info), settings)

    @strawberry.mutation
    async def delete_account(self, info: Info, confirmed_account: str) -> JSON:
        return await services.request_deletion(token(info), confirmed_account)

    @strawberry.mutation
    async def preview_write(self, info: Info, audit_id: str, finding_id: str) -> JSON:
        return await writeback.preview(token(info), audit_id, finding_id)

    @strawberry.mutation
    async def apply_write(self, info: Info, id: str, confirmed_value: str) -> JSON:
        return await writeback.apply(token(info), id, confirmed_value)


@strawberry.type
class Progress:
    @strawberry.subscription
    async def audit_progress(self, info: Info, id: str) -> AsyncGenerator[JSON, None]:
        previous = None
        while True:
            report = await services.get_audit(token(info), id)
            if report != previous:
                yield report
                previous = report
            if report["state"] not in ("queued", "running"):
                break
            await asyncio.sleep(3)


class SafeSchema(strawberry.Schema):
    def process_errors(self, errors, execution_context=None):
        for error in errors:
            original = error.original_error
            code, status = classify(original) if original else ("invalid_output", None)
            emit(
                "request_failed",
                stage="api",
                outcome="failure",
                severity="error",
                error_code=code,
                http_status=status,
            )
            error.message = (
                original.detail
                if isinstance(original, HTTPException) and isinstance(original.detail, str)
                else "Falha na operação GraphQL"
            )
            error.extensions = {}


schema = SafeSchema(query=Query, mutation=Mutation, subscription=Progress)
router = GraphQLRouter(schema, graphql_ide=None, subscription_protocols=["graphql-transport-ws"])

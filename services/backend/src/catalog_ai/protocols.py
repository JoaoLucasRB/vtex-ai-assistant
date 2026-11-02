import json
from contextvars import ContextVar

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.apps import A2AStarletteApplication
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import TaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentSkill,
    Artifact,
    DataPart,
    Part,
    Task,
    TaskState,
    TaskStatus,
)
from a2a.utils import new_task
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select

from catalog_ai import services
from catalog_ai.config import settings
from catalog_ai.db import Record, database
from catalog_ai.security import authorize

protocol_token: ContextVar[str] = ContextVar("protocol_token")


async def read_product(product_id: str) -> dict:
    """Lê cadastro na conta autenticada; não aceita conta arbitrária."""
    return await services.product(protocol_token.get(), product_id)


async def start_audit(
    product_ids: list[str],
    idempotency_key: str,
    analyses: list[str] | None = None,
    parameters: dict | None = None,
) -> dict:
    """Inicia auditoria sem aplicar alterações."""
    return await services.start_audit(
        protocol_token.get(), product_ids, idempotency_key, analyses, parameters
    )


async def audit_status(audit_id: str) -> dict:
    """Consulta estado, evidências e resultados da auditoria autorizada."""
    return await services.get_audit(protocol_token.get(), audit_id)


async def analysis_availability() -> list[dict]:
    """Lista tipos finitos de análise e contexto necessário; acesso à fonte é validado no servidor."""
    return await services.analysis_availability(protocol_token.get())


class TenantTaskStore(TaskStore):
    async def save(self, task: Task, context=None) -> None:
        actor = await authorize(protocol_token.get())
        job_id = (task.metadata or {}).get("auditId")
        if job_id:
            await services.get_audit(protocol_token.get(), job_id)
        with database(actor.tenant_id, actor.user_id) as db:
            row = db.scalar(select(Record).where(Record.kind == "a2a", Record.key == task.id))
            if row:
                row.data = task.model_dump(mode="json")
            else:
                db.add(
                    Record(
                        tenant_id=actor.tenant_id,
                        owner_user_id=actor.user_id,
                        kind="a2a",
                        key=task.id,
                        data=task.model_dump(mode="json"),
                    )
                )

    async def get(self, task_id: str, context=None) -> Task | None:
        actor = await authorize(protocol_token.get())
        with database(actor.tenant_id, actor.user_id) as db:
            row = db.scalar(select(Record).where(Record.kind == "a2a", Record.key == task_id))
            if not row:
                return None
            task = Task.model_validate(row.data)
        job_id = (task.metadata or {}).get("auditId")
        if job_id:
            job = await services.get_audit(protocol_token.get(), job_id)
            mapping = {
                "queued": TaskState.submitted,
                "running": TaskState.working,
                "completed": TaskState.completed,
                "partial": TaskState.completed,
                "failed": TaskState.failed,
                "cancelled": TaskState.canceled,
            }
            task.status = TaskStatus(state=mapping[job["state"]])
            task.artifacts = [Artifact(artifact_id=job_id, parts=[Part(root=DataPart(data=job))])]
        return task

    async def delete(self, task_id: str, context=None) -> None:
        actor = await authorize(protocol_token.get())
        with database(actor.tenant_id, actor.user_id) as db:
            row = db.scalar(select(Record).where(Record.kind == "a2a", Record.key == task_id))
            if row:
                db.delete(row)


class AuditExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        request = json.loads(context.get_user_input())
        job = await services.start_audit(
            protocol_token.get(),
            request["productIds"],
            request.get("idempotencyKey", context.task_id),
            request.get("analyses"),
            request.get("parameters"),
        )
        if context.message is None:
            raise ValueError("Mensagem ausente")
        task = new_task(context.message)
        task.metadata = {"auditId": job["id"]}
        task.status = TaskStatus(state=TaskState.working)
        await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.add_artifact([Part(root=DataPart(data={"auditId": job["id"]}))])
        await updater.update_status(TaskState.working, final=True)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task
        if not task or not task.metadata or not task.metadata.get("auditId"):
            raise ValueError("Tarefa inexistente")
        await services.cancel_audit(protocol_token.get(), task.metadata["auditId"])
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        # Cancellation is cooperative; don't falsely report immediate cancellation.
        await updater.update_status(TaskState.working, final=True)


card = AgentCard(
    name="VTEX Catalog AI",
    description="Auditor de catálogo com evidências",
    url=settings().public_url + "/a2a/",
    version="0.1.0",
    protocol_version="0.3.0",
    capabilities=AgentCapabilities(streaming=False),
    default_input_modes=["text/plain"],
    default_output_modes=["application/json"],
    skills=[
        AgentSkill(
            id="catalog-audit",
            name="Auditar catálogo",
            description="Recebe JSON com productIds, idempotencyKey e opcionais analyses/parameters; resultados JSON por tipo, sem escrita",
            tags=["vtex", "audit"],
        )
    ],
)
a2a = A2AStarletteApplication(
    card, DefaultRequestHandler(AuditExecutor(), TenantTaskStore())
).build()


def create_mcp():
    mcp = FastMCP(
        "VTEX Catalog AI",
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["localhost:*", "127.0.0.1:*", settings().public_url.split("://")[-1]],
            allowed_origins=[settings().public_url],
        ),
    )
    for tool in (read_product, start_audit, audit_status, analysis_availability):
        mcp.tool()(tool)
    return mcp

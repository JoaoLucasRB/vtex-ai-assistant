"""Allowlisted, best-effort diagnostics. Never accept payloads or exception messages."""

import atexit
import json
import logging
import queue
import re
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session as DBSession

from catalog_ai.config import settings
from catalog_ai.db import DiagnosticEvent

Code = Literal[
    "authentication",
    "permission_denied",
    "timeout",
    "network",
    "rate_limit",
    "provider_unavailable",
    "invalid_output",
    "evidence_rejected",
    "budget_blocked",
    "unexpected",
]
EventName = Literal[
    "external_call",
    "job_enqueued",
    "job_started",
    "job_recovered",
    "job_retry",
    "job_cancel_requested",
    "job_finished",
    "output_validation",
    "evidence_validation",
    "budget_blocked",
    "startup",
    "shutdown",
    "request_failed",
    "persistence_failed",
    "queue_overflow",
    "invalid_diagnostic",
    "library_error",
    "maintenance_finished",
]
Operation = Literal[
    "identity_validate",
    "catalog_probe",
    "product_read",
    "sku_read",
    "specifications_read",
    "categories_read",
    "permission_check",
    "catalog_write",
    "catalog_other",
    "ai_analyze",
    "chat_interpret",
    "chat_explain",
    "analysis_read",
    "image_analyze",
    "orders_read",
    "pricing_read",
    "inventory_read",
    "simulation_read",
    "reviews_read",
    "public_asset_read",
    "image_model_probe",
]
request_id: ContextVar[str | None] = ContextVar("diagnostic_request", default=None)
tenant_id: ContextVar[str | None] = ContextVar("diagnostic_tenant", default=None)
audit_id: ContextVar[str | None] = ContextVar("diagnostic_audit", default=None)
product_id: ContextVar[str | None] = ContextVar("diagnostic_product", default=None)
attempt: ContextVar[int | None] = ContextVar("diagnostic_attempt", default=None)
process_name: Literal["api", "worker", "maintenance", "cli"] = "api"


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: UUID = Field(default_factory=uuid4)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    tenant_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    audit_id: UUID | None = None
    product_id: str | None = Field(default=None, pattern=r"^\d{1,30}$")
    request_id: UUID | None = None
    correlation_id: UUID | None = None
    process: Literal["api", "worker", "maintenance", "cli"] = "api"
    event: EventName
    original_event: EventName | None = None
    stage: Literal["api", "auth", "catalog", "ai", "queue", "worker", "maintenance", "diagnostics"]
    outcome: Literal["success", "failure", "partial", "cancelled", "retry", "queued"]
    severity: Literal["info", "warning", "error"] = "info"
    error_code: Code | None = None
    duration_ms: int | None = Field(default=None, ge=0, le=86400000)
    attempt: int | None = Field(default=None, ge=0, le=100)
    provider: Literal["vtex", "groq"] | None = None
    operation: Operation | None = None
    http_status: int | None = Field(default=None, ge=100, le=599)
    provider_request_id: str | None = Field(
        default=None,
        max_length=100,
        pattern=r"^(?:[0-9a-fA-F-]{36}|req_[a-zA-Z0-9_-]{1,80}|chatcmpl-[a-zA-Z0-9_-]{1,80})$",
    )
    model: str | None = Field(default=None, max_length=100, pattern=r"^[a-zA-Z0-9/_:.+-]{1,100}$")
    prompt_version: str | None = Field(default=None, max_length=20, pattern=r"^[0-9.]{1,20}$")
    tokens: int | None = Field(default=None, ge=0, le=100000000)
    rejected_count: int | None = Field(default=None, ge=0, le=10000)


def classify(exc: BaseException) -> tuple[Code, int | None]:
    import groq

    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if not isinstance(status, int) or not 100 <= status <= 599:
        status = None
    if status == 401:
        return "authentication", status
    if status == 403:
        return "permission_denied", status
    if status == 429:
        return "rate_limit", status
    if isinstance(exc, (TimeoutError, httpx.TimeoutException, groq.APITimeoutError)):
        return "timeout", status
    if isinstance(exc, (httpx.NetworkError, groq.APIConnectionError)):
        return "network", status
    if status and status >= 500:
        return "provider_unavailable", status
    if (
        isinstance(exc, (json.JSONDecodeError, ValidationError))
        or type(exc).__name__ == "InvalidModelOutput"
    ):
        return "invalid_output", status
    # Provider validation errors may contain catalog/model content; inspect codes only.
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else None
    if isinstance(error, dict) and error.get("code") in ("json_validate_failed", "tool_use_failed"):
        return "invalid_output", status
    return "unexpected", status


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # Never interpolate record.msg/args or format exception messages.
        event = getattr(record, "diagnostic_event", None)
        result = (
            event.model_dump(mode="json", exclude_none=True)
            if isinstance(event, Event)
            else {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "event": "library_error",
                "process": process_name,
                "severity": record.levelname.lower(),
            }
        )
        if not isinstance(event, Event):
            for key, value in (
                ("request_id", request_id.get()),
                ("correlation_id", audit_id.get() or request_id.get()),
            ):
                if value:
                    try:
                        result[key] = str(UUID(value))
                    except (ValueError, TypeError):
                        pass
        if record.exc_info and record.exc_info[0]:
            result["exception_class"] = record.exc_info[0].__name__[:80]
            tb = record.exc_info[2]
            frames: list[dict[str, Any]] = []
            while tb and len(frames) < 12:
                frames.append(
                    {"file": Path(tb.tb_frame.f_code.co_filename).name[:80], "line": tb.tb_lineno}
                )
                tb = tb.tb_next
            result["frames"] = frames
        return json.dumps(result, ensure_ascii=True)


def json_log(event: Event):
    try:
        logging.getLogger("catalog_ai.diagnostics").log(
            {"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}[
                event.severity
            ],
            "",
            extra={"diagnostic_event": event},
        )
    except Exception:
        pass


def configure_logging(process: Literal["api", "worker", "maintenance", "cli"]):
    global process_name
    process_name = process
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in (
        "httpx",
        "httpcore",
        "groq",
        "langchain",
        "langsmith",
        "uvicorn.access",
        "uvicorn.error",
        "strawberry.execution",
        "sqlalchemy.engine",
    ):
        logger = logging.getLogger(name)
        logger.handlers = [logging.NullHandler()]
        logger.propagate = False


@contextmanager
def scope(**values):
    variables: dict[str, ContextVar[Any]] = {
        "tenant_id": tenant_id,
        "audit_id": audit_id,
        "product_id": product_id,
        "request_id": request_id,
        "attempt": attempt,
    }
    tokens = [(variables[k], variables[k].set(v)) for k, v in values.items()]
    try:
        yield
    finally:
        for variable, token in reversed(tokens):
            variable.reset(token)


class Writer:
    def __init__(self):
        self.events: queue.Queue[Event] = queue.Queue(maxsize=1000)
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.engine = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.engine = create_engine(
            settings().database_url,
            pool_size=2,
            max_overflow=0,
            pool_timeout=1,
            connect_args={
                "connect_timeout": 1,
                "options": "-c statement_timeout=1000 -c lock_timeout=1000",
            },
        )
        self.stop.clear()
        self.thread = threading.Thread(target=self.run, daemon=True, name="diagnostic-writer")
        self.thread.start()

    def persist(self, event: Event):
        if self.engine is None:
            raise RuntimeError()
        with DBSession(self.engine) as db, db.begin():
            db.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"),
                {"tenant": event.tenant_id},
            )
            db.add(
                DiagnosticEvent(
                    id=str(event.id),
                    tenant_id=event.tenant_id,
                    audit_id=str(event.audit_id) if event.audit_id else None,
                    product_id=event.product_id,
                    request_id=str(event.request_id) if event.request_id else None,
                    created_at=event.created_at,
                    severity=event.severity,
                    error_code=event.error_code,
                    data=event.model_dump(mode="json", exclude_none=True),
                )
            )

    def run(self):
        while not self.stop.is_set() or not self.events.empty():
            try:
                event = self.events.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                self.persist(event)
            except Exception:
                json_log(
                    event.model_copy(
                        update={
                            "event": "persistence_failed",
                            "original_event": event.event,
                            "severity": "error",
                        }
                    )
                )
            finally:
                self.events.task_done()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
        if self.thread and self.thread.is_alive():
            return  # daemon may finish outstanding writes; never block audit shutdown
        if self.engine:
            self.engine.dispose()
        self.thread = None


writer = Writer()
atexit.register(writer.close)


def emit(event: EventName, *, stage="worker", outcome="success", **fields):
    try:
        value = Event.model_validate(
            dict(
                event=event,
                stage=stage,
                outcome=outcome,
                process=process_name,
                tenant_id=tenant_id.get(),
                audit_id=audit_id.get(),
                product_id=product_id.get(),
                request_id=request_id.get(),
                correlation_id=audit_id.get() or request_id.get(),
                attempt=attempt.get(),
                **fields,
            )
        )
        if not value.tenant_id or not writer.thread or not writer.thread.is_alive():
            json_log(value)
            return
        try:
            writer.events.put_nowait(value)
        except queue.Full:
            json_log(
                value.model_copy(
                    update={
                        "event": "queue_overflow",
                        "original_event": value.event,
                        "severity": "error",
                    }
                )
            )
    except Exception:
        json_log(
            Event(
                event="invalid_diagnostic",
                stage="diagnostics",
                outcome="failure",
                severity="warning",
                process=process_name,
            )
        )


@asynccontextmanager
async def external_call(provider: Literal["vtex", "groq"], operation: Operation, **fields):
    start = time.monotonic()
    metadata: dict[str, Any] = {}
    try:
        yield metadata
    except BaseException as exc:
        code, status = classify(exc)
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", {})
        emit(
            "external_call",
            stage="ai" if provider == "groq" else "catalog",
            outcome="failure",
            provider=provider,
            operation=operation,
            severity="error",
            error_code=code,
            http_status=status,
            provider_request_id=provider_id(headers.get("x-request-id")),
            duration_ms=min(86400000, int((time.monotonic() - start) * 1000)),
            **fields,
        )
        raise
    else:
        status = metadata.get("http_status")
        failed = isinstance(status, int) and status >= 400
        final_code: Code | None = (
            (
                "authentication"
                if status == 401
                else "permission_denied"
                if status == 403
                else "rate_limit"
                if status == 429
                else "provider_unavailable"
                if isinstance(status, int) and status >= 500
                else "unexpected"
            )
            if failed
            else None
        )
        emit(
            "external_call",
            stage="ai" if provider == "groq" else "catalog",
            outcome="failure" if failed else "success",
            provider=provider,
            operation=operation,
            severity="error" if failed else "info",
            error_code=final_code,
            duration_ms=min(86400000, int((time.monotonic() - start) * 1000)),
            **fields,
            **metadata,
        )


def provider_id(value: str | None) -> str | None:
    if value and re.fullmatch(
        r"(?:[0-9a-fA-F-]{36}|req_[a-zA-Z0-9_-]{1,80}|chatcmpl-[a-zA-Z0-9_-]{1,80})", value
    ):
        return value
    return None

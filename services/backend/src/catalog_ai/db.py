import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from catalog_ai.config import settings

database_user: ContextVar[str | None] = ContextVar("database_user", default=None)


def now() -> datetime:
    return datetime.now(timezone.utc)


def uid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String)
    access_hash: Mapped[str] = mapped_column(String, unique=True)
    refresh_hash: Mapped[str] = mapped_column(String, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    absolute_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capabilities: Mapped[list[str]] = mapped_column(JSON)
    source_access: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    vtex_token: Mapped[str] = mapped_column(String)
    revoked: Mapped[bool] = mapped_column(default=False)


class Nonce(Base):
    __tablename__ = "nonces"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LinkCode(Base):
    __tablename__ = "link_codes"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    challenge: Mapped[str] = mapped_column(String)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("sessions.id"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed: Mapped[bool] = mapped_column(default=False)
    account: Mapped[str | None] = mapped_column(String, nullable=True)
    handoff_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    flow: Mapped[str] = mapped_column(String, default="admin", server_default="admin")


class Record(Base):
    __tablename__ = "records"
    __table_args__ = (
        Index("ix_records_owner_time", "tenant_id", "owner_user_id", "created_at", "id"),
        Index(
            "uq_records_shared",
            "tenant_id",
            "kind",
            "key",
            unique=True,
            postgresql_where=text("kind NOT IN ('conversation','review','a2a','write')"),
        ),
        Index(
            "uq_records_private",
            "tenant_id",
            "owner_user_id",
            "kind",
            "key",
            unique=True,
            postgresql_where=text("kind IN ('conversation','review','a2a','write')"),
        ),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    owner_user_id: Mapped[str | None] = mapped_column(
        String, nullable=True, default=database_user.get
    )
    kind: Mapped[str] = mapped_column(String, index=True)
    key: Mapped[str] = mapped_column(String)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "owner_user_id", "idempotency_key", name="uq_jobs_owner_idempotency"
        ),
        Index("ix_jobs_owner_time", "tenant_id", "owner_user_id", "created_at", "id"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    owner_user_id: Mapped[str | None] = mapped_column(
        String, nullable=True, default=database_user.get
    )
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"))
    idempotency_key: Mapped[str] = mapped_column(String)
    request_hash: Mapped[str] = mapped_column(String)
    product_ids: Mapped[list[str]] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String, default="queued")
    results: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    attempts: Mapped[int] = mapped_column(default=0)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    lease_owner: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DiagnosticEvent(Base):
    __tablename__ = "diagnostic_events"
    __table_args__ = (
        Index("ix_diagnostics_tenant_time", "tenant_id", "created_at", "id"),
        Index("ix_diagnostics_tenant_audit_time", "tenant_id", "audit_id", "created_at", "id"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    audit_id: Mapped[str | None] = mapped_column(String, nullable=True)
    product_id: Mapped[str | None] = mapped_column(String, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    severity: Mapped[str] = mapped_column(String)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)


class CollectionSchedule(Base):
    __tablename__ = "collection_schedules"
    __table_args__ = (UniqueConstraint("tenant_id", "owner_user_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    owner_user_id: Mapped[str] = mapped_column(String)
    product_ids: Mapped[list[str]] = mapped_column(JSON)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(default=False)
    state: Mapped[str] = mapped_column(String, default="disabled")
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "owner_user_id", "job_id", "product_id", "analysis_type"),
        Index(
            "ix_observations_owner_product_time",
            "tenant_id",
            "owner_user_id",
            "product_id",
            "created_at",
        ),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    owner_user_id: Mapped[str] = mapped_column(String)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    product_id: Mapped[str] = mapped_column(String)
    analysis_type: Mapped[str] = mapped_column(String)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


engine = create_engine(settings().database_url, pool_pre_ping=True)
Factory = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def database(tenant: str | None = None, user_id: str | None = None):
    token = database_user.set(user_id)
    try:
        with Factory.begin() as db:
            if tenant:
                db.execute(
                    text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": tenant}
                )
            db.execute(
                text("SELECT set_config('app.user_id', :user, true)"), {"user": user_id or ""}
            )
            yield db
    finally:
        database_user.reset(token)

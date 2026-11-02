import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select, text

from catalog_ai.config import settings
from catalog_ai.db import LinkCode, Session, database, now
from catalog_ai.diagnostics import classify, configure_logging, emit, scope, writer
from catalog_ai.extension_auth import complete_cookie_login, start_cookie_login
from catalog_ai.graphql_api import router
from catalog_ai.protocols import a2a, create_mcp, protocol_token
from catalog_ai.security import authorize, bearer, create_session, digest, mint, pkce, verify_bridge


@asynccontextmanager
async def lifespan(app):
    configure_logging("api")
    writer.start()
    emit("startup", stage="api")
    try:
        async with app.state.mcp.session_manager.run():
            yield
    finally:
        emit("shutdown", stage="api")
        await asyncio.to_thread(writer.close)


def create_app():
    mcp = create_mcp()
    app = FastAPI(title="VTEX Catalog AI", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.mcp = mcp

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # Pydantic's default errors include the received input, including credentials.
        return JSONResponse({"detail": "Dados da solicitação inválidos"}, status_code=422)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[s.strip() for s in settings().cors_origins.split(",") if s.strip()],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Mcp-Protocol-Version", "Mcp-Session-Id"],
        expose_headers=["Mcp-Session-Id", "X-Request-ID"],
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and int(length) > 2_000_000:
            return JSONResponse({"detail": "Corpo muito grande"}, 413)
        context = None
        try:
            if request.url.path.startswith(("/mcp", "/a2a")):
                token = bearer(request.headers.get("authorization"))
                await authorize(token)
                context = protocol_token.set(token)
            return await call_next(request)
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, exc.status_code)
        finally:
            if context:
                protocol_token.reset(context)

    @app.middleware("http")
    async def diagnostics_context(request: Request, call_next):
        identifier = str(uuid4())
        with scope(
            request_id=identifier, tenant_id=None, audit_id=None, product_id=None, attempt=None
        ):
            try:
                response = await call_next(request)
                if response.status_code >= 400:
                    code = (
                        "authentication"
                        if response.status_code == 401
                        else "permission_denied"
                        if response.status_code == 403
                        else "unexpected"
                    )
                    emit(
                        "request_failed",
                        stage="api",
                        outcome="failure",
                        severity="warning",
                        error_code=code,
                        http_status=response.status_code,
                    )
            except Exception as exc:
                code, status = classify(exc)
                logging.getLogger("catalog_ai.api").error("", exc_info=True)
                emit(
                    "request_failed",
                    stage="api",
                    outcome="failure",
                    severity="error",
                    error_code=code,
                    http_status=status,
                )
                response = JSONResponse({"detail": "Falha interna", "requestId": identifier}, 500)
            response.headers["X-Request-ID"] = identifier
            return response

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        try:
            with database() as db:
                db.execute(text("SELECT 1"))
            return {"status": "ready"}
        except Exception:
            return JSONResponse({"status": "not_ready"}, 503)

    @app.post("/auth/bridge")
    async def bridge(request: Request):
        raw = await request.body()
        payload = verify_bridge(raw, request.headers.get("x-bridge-signature", ""))
        return await create_session(payload)

    class Refresh(BaseModel):
        refresh_token: str = Field(min_length=20, max_length=256)

    @app.post("/auth/refresh")
    async def refresh(body: Refresh):
        # Validate before rotating; lock and compare again to reject concurrent replay.
        with database() as db:
            session = db.scalar(
                select(Session).where(Session.refresh_hash == digest(body.refresh_token))
            )
            if not session or session.revoked or session.absolute_at <= now():
                raise HTTPException(401, "Sessão expirada")
            identifier = session.id
            from catalog_ai.integrations import verify_vtex
            from catalog_ai.security import decrypt

            caps = await verify_vtex(
                session.tenant_id, decrypt(session.vtex_token), session.user_id
            )
        with database() as db:
            session = db.scalar(select(Session).where(Session.id == identifier).with_for_update())
            if session.refresh_hash != digest(body.refresh_token) or session.revoked:
                raise HTTPException(401, "Renovação já utilizada")
            session.capabilities = caps
            session.verified_at = now()
            return mint(db, session)

    @app.post("/auth/logout")
    async def logout(request: Request):
        actor = await authorize(bearer(request.headers.get("authorization")))
        with database() as db:
            session = db.get(Session, actor.id)
            session.revoked = True
        return {"ok": True}

    @app.post("/auth/session")
    async def session_status(request: Request):
        actor = await authorize(bearer(request.headers.get("authorization")), sensitive=True)
        return {"account": actor.tenant_id, "userId": actor.user_id, "capabilities": actor.capabilities}

    class Challenge(BaseModel):
        challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
        account: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")

    class CookieChallenge(BaseModel):
        model_config = ConfigDict(extra="forbid")
        account: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
        challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")

    class CookieComplete(BaseModel):
        model_config = ConfigDict(extra="forbid")
        code: str = Field(min_length=32, max_length=128)
        verifier: str = Field(min_length=43, max_length=128, pattern=r"^[A-Za-z0-9._~-]+$")
        token: SecretStr = Field(min_length=1, max_length=16384)

    @app.post("/auth/extension/cookie/start")
    def cookie_start(body: CookieChallenge):
        return start_cookie_login(body.account, body.challenge)

    @app.post("/auth/extension/cookie/complete")
    async def cookie_complete(body: CookieComplete):
        return await complete_cookie_login(body.code, body.verifier, body.token.get_secret_value())

    @app.post("/auth/extension/start")
    def extension_start(body: Challenge):
        identifier = secrets.token_urlsafe(32)
        handoff = secrets.token_urlsafe(32) if body.account else None
        seconds = 600 if body.account else 120
        with database() as db:
            db.add(
                LinkCode(
                    id=digest(identifier),
                    challenge=body.challenge,
                    expires_at=now() + timedelta(seconds=seconds),
                    consumed=False,
                    account=body.account,
                    handoff_hash=digest(handoff) if handoff else None,
                )
            )
        return {"code": identifier, "expiresIn": seconds, "handoff": handoff}

    class Approve(BaseModel):
        code: str = Field(min_length=32, max_length=128)

    class Handoff(Approve):
        handoff: str = Field(min_length=32, max_length=128)

    @app.post("/auth/extension/complete")
    async def extension_complete(body: Handoff, request: Request):
        actor = await authorize(bearer(request.headers.get("authorization")), sensitive=True)
        with database() as db:
            code = db.scalar(
                select(LinkCode).where(LinkCode.id == digest(body.code)).with_for_update()
            )
            if (
                not code
                or code.flow != "admin"
                or code.consumed
                or code.expires_at <= now()
                or not code.handoff_hash
                or not secrets.compare_digest(code.handoff_hash, digest(body.handoff))
            ):
                raise HTTPException(400, "Tentativa inválida ou expirada")
            if code.account != actor.tenant_id:
                raise HTTPException(403, "Conta diferente da solicitada")
            if code.session_id and code.session_id != actor.id:
                raise HTTPException(409, "Tentativa já vinculada")
            code.session_id = actor.id
        return {"ok": True}

    @app.post("/auth/extension/approve")
    async def extension_approve(body: Approve, request: Request):
        actor = await authorize(bearer(request.headers.get("authorization")), sensitive=True)
        with database() as db:
            code = db.scalar(
                select(LinkCode).where(LinkCode.id == digest(body.code)).with_for_update()
            )
            if (
                not code
                or code.flow != "admin"
                or code.expires_at <= now()
                or code.consumed
                or code.session_id
                or code.handoff_hash
            ):
                raise HTTPException(400, "Conexão expirada ou já aprovada")
            code.session_id = actor.id
        return {"ok": True}

    class Exchange(Approve):
        verifier: str = Field(min_length=43, max_length=128, pattern=r"^[A-Za-z0-9._~-]+$")

    @app.post("/auth/extension/cancel")
    def extension_cancel(body: Exchange):
        with database() as db:
            code = db.scalar(
                select(LinkCode).where(LinkCode.id == digest(body.code)).with_for_update()
            )
            if not code or pkce(body.verifier) != code.challenge:
                raise HTTPException(400, "Tentativa inválida")
            code.consumed = True
        return {"ok": True}

    @app.post("/auth/extension/exchange")
    async def extension_exchange(body: Exchange):
        with database() as db:
            code = db.scalar(
                select(LinkCode).where(LinkCode.id == digest(body.code)).with_for_update()
            )
            if (
                not code
                or code.flow != "admin"
                or code.consumed
                or code.expires_at <= now()
                or pkce(body.verifier) != code.challenge
            ):
                raise HTTPException(400, "Código inválido")
            if not code.session_id:
                raise HTTPException(409, "Aguardando aprovação no Admin")
            source = db.get(Session, code.session_id)
            if source.revoked or source.absolute_at <= now():
                raise HTTPException(401, "Sessão de origem expirada")
            from catalog_ai.integrations import verify_vtex
            from catalog_ai.security import decrypt

            caps = await verify_vtex(source.tenant_id, decrypt(source.vtex_token), source.user_id)
            if "read" not in caps or (code.account and code.account != source.tenant_id):
                raise HTTPException(403, "Conexão não autorizada")
            code.consumed = True
            # Independent connection: refreshing extension must not invalidate dashboard.
            from catalog_ai.db import uid

            clone = Session(
                id=uid(),
                tenant_id=source.tenant_id,
                user_id=source.user_id,
                absolute_at=source.absolute_at,
                verified_at=source.verified_at,
                vtex_token=source.vtex_token,
                capabilities=caps,
                revoked=False,
            )
            return mint(db, clone)

    app.include_router(router, prefix="/graphql")
    app.mount("/mcp", mcp.streamable_http_app())
    app.mount("/a2a", a2a)

    return app


app = create_app()

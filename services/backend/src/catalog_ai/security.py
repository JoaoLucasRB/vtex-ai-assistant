import base64
import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Literal

from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from catalog_ai.config import settings
from catalog_ai.db import Nonce, Session, Tenant, database, now, uid
from catalog_ai.diagnostics import tenant_id
from catalog_ai.integrations import account_name, verify_vtex


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def encrypt(value: str) -> str:
    return Fernet(settings().credential_key.encode()).encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return Fernet(settings().credential_key.encode()).decrypt(value.encode()).decode()


def verify_bridge(raw: bytes, signature: str) -> dict:
    secret = settings().bridge_secret
    if len(secret) < 32 or not hmac.compare_digest(
        hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), signature
    ):
        raise HTTPException(401, "Confirmação inválida")

    class Proof(BaseModel):
        account: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
        user: str = Field(min_length=1, max_length=256)
        token: str = Field(min_length=1, max_length=16384)
        nonce: str = Field(min_length=24, max_length=128)
        timestamp: float = Field(allow_inf_nan=False)
        audience: Literal["catalog-ai"]

    try:
        payload = Proof.model_validate_json(raw).model_dump()
    except ValidationError:
        raise HTTPException(401, "Confirmação malformada") from None
    timestamp = payload.get("timestamp", 0)
    if abs(now().timestamp() - timestamp) > 60 or payload.get("audience") != "catalog-ai":
        raise HTTPException(401, "Confirmação expirada ou audiência inválida")
    account_name(payload["account"])
    nonce = payload.get("nonce", "")
    if len(nonce) < 24:
        raise HTTPException(401, "Nonce inválido")
    with database() as db:
        if db.get(Nonce, nonce):
            raise HTTPException(401, "Confirmação já utilizada")
        db.add(Nonce(id=nonce, expires_at=now() + timedelta(minutes=2)))
    return payload


def mint(db, session: Session) -> dict:
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    session.access_hash, session.refresh_hash = digest(access), digest(refresh)
    session.expires_at = min(now() + timedelta(minutes=15), session.absolute_at)
    db.add(session)
    return {
        "accessToken": access,
        "refreshToken": refresh,
        "account": session.tenant_id,
        "expiresAt": session.expires_at.isoformat(),
        "userId": session.user_id,
        "capabilities": session.capabilities,
    }


async def create_session(payload: dict) -> dict:
    capabilities = await verify_vtex(payload["account"], payload["token"], payload["user"])
    with database() as db:
        return persist_session(
            db, payload["account"], payload["user"], payload["token"], capabilities
        )


def persist_session(db, account: str, user: str, token: str, capabilities: list[str]) -> dict:
    db.execute(insert(Tenant).values(id=account, config={}).on_conflict_do_nothing())
    session = Session(
        id=uid(),
        tenant_id=account,
        user_id=user,
        capabilities=capabilities,
        vtex_token=encrypt(token),
        absolute_at=now() + timedelta(hours=8),
        verified_at=now(),
        revoked=False,
    )
    return mint(db, session)


async def authorize(token: str, capability: str = "read", sensitive: bool = False) -> Session:
    with database() as db:
        session = db.scalar(select(Session).where(Session.access_hash == digest(token)))
        if (
            not session
            or session.revoked
            or session.expires_at <= now()
            or session.absolute_at <= now()
        ):
            raise HTTPException(401, "Sessão expirada")
        if sensitive or (now() - session.verified_at).total_seconds() >= 300:
            caps = await verify_vtex(
                session.tenant_id, decrypt(session.vtex_token), session.user_id
            )
            session.capabilities = caps
            session.verified_at = now()
        if capability not in session.capabilities:
            message = {
                "admin": "Administração da aplicação restrita a usuários autorizados",
                "write": "Escrita no catálogo não autorizada para este usuário",
            }.get(capability, "Operação não autorizada")
            raise HTTPException(403, message)
        db.flush()
        db.expunge(session)
        tenant_id.set(session.tenant_id)
        return session


def bearer(header: str | None) -> str:
    if not header or not header.startswith("Bearer "):
        raise HTTPException(401, "Autenticação obrigatória")
    return header[7:]


def pkce(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

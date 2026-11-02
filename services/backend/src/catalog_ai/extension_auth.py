"""Cookie credentials are accepted only for account-bound, one-use PKCE attempts."""

import secrets
from datetime import timedelta

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from catalog_ai.db import LinkCode, database, now
from catalog_ai.integrations import account_name, identify_vtex
from catalog_ai.security import digest, persist_session, pkce


def start_cookie_login(account: str, challenge: str) -> dict:
    account_name(account)
    code = secrets.token_urlsafe(32)
    with database() as db:
        db.add(
            LinkCode(
                id=digest(code),
                account=account,
                challenge=challenge,
                flow="cookie",
                consumed=False,
                expires_at=now() + timedelta(minutes=10),
            )
        )
    return {"code": code, "expiresIn": 600}


def valid_attempt(row: LinkCode | None, verifier: str) -> bool:
    return bool(
        row
        and row.flow == "cookie"
        and not row.consumed
        and row.expires_at > now()
        and secrets.compare_digest(row.challenge, pkce(verifier))
    )


async def complete_cookie_login(code: str, verifier: str, token: str) -> dict:
    with database() as db:
        attempt = db.get(LinkCode, digest(code))
        if not valid_attempt(attempt, verifier):
            raise HTTPException(400, "Tentativa inválida ou expirada")
        account = attempt.account
    if not account:
        raise HTTPException(400, "Conta inválida")
    try:
        user, capabilities = await identify_vtex(account, token)
    except httpx.HTTPError:
        raise HTTPException(503, "Validação VTEX indisponível") from None
    # Do not hold a database lock while contacting VTEX. Recheck after validation.
    with database() as db:
        attempt = db.scalar(select(LinkCode).where(LinkCode.id == digest(code)).with_for_update())
        if not valid_attempt(attempt, verifier) or attempt.account != account:
            raise HTTPException(400, "Tentativa inválida ou expirada")
        attempt.consumed = True
        return persist_session(db, account, user, token, capabilities)

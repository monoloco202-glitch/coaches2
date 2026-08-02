import logging
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, WebAuthSession
from webapi.telegram_verify import verify_telegram_id_token

logger = logging.getLogger(__name__)

router = APIRouter()


class TelegramAuthRequest(BaseModel):
    id_token: str


class TelegramAuthResponse(BaseModel):
    session_token: str


@router.post("/auth/telegram", response_model=TelegramAuthResponse)
async def auth_telegram(payload: TelegramAuthRequest):
    try:
        claims = verify_telegram_id_token(payload.id_token)
    except jwt.PyJWTError as exc:
        logger.warning("Telegram id_token verification failed: %s", type(exc).__name__)
        raise HTTPException(status_code=401, detail="Token inválido o expirado.")

    try:
        telegram_id = int(claims["id"])
    except (KeyError, TypeError, ValueError):
        logger.warning("Telegram id_token claims missing/invalid 'id' claim: keys=%r", list(claims.keys()))
        raise HTTPException(status_code=401, detail="Token inválido o expirado.")
    phone_number = claims.get("phone_number")

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == telegram_id)
        )).scalar_one_or_none()
        if not user:
            logger.info("Telegram auth: no bot account for telegram_id=%s", telegram_id)
            raise HTTPException(
                status_code=404,
                detail="No tenés cuenta todavía. Escribí /start en el bot primero.",
            )

        if phone_number:
            user.phone_number = phone_number

        session_token = secrets.token_urlsafe(32)
        db.add(WebAuthSession(
            token=session_token,
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        ))
        await db.commit()

    logger.info("Telegram auth succeeded for user_id=%s", user.id)
    return TelegramAuthResponse(session_token=session_token)

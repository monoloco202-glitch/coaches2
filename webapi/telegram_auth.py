import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, WebAuthSession
from webapi.telegram_verify import verify_telegram_id_token

router = APIRouter()


class TelegramAuthRequest(BaseModel):
    id_token: str


class TelegramAuthResponse(BaseModel):
    session_token: str


@router.post("/auth/telegram", response_model=TelegramAuthResponse)
async def auth_telegram(payload: TelegramAuthRequest):
    try:
        claims = verify_telegram_id_token(payload.id_token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Token inválido o expirado.")

    telegram_id = claims["id"]
    phone_number = claims.get("phone_number")

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == telegram_id)
        )).scalar_one_or_none()
        if not user:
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

    return TelegramAuthResponse(session_token=session_token)

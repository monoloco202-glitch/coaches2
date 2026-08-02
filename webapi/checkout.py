import logging
import time
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from bot.config import settings
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, WebAuthSession
from bot.pricing import TOKEN_PACKS
from webapi.culqi_client import create_order, attach_order_metadata

logger = logging.getLogger(__name__)

router = APIRouter()


class CheckoutRequest(BaseModel):
    session_token: str
    pack_index: int
    email: EmailStr


class CheckoutResponse(BaseModel):
    order_id: str
    public_key: str
    amount: int
    currency: str


@router.get("/packs")
async def list_packs():
    return [
        {"label": p["label"], "tokens": p["tokens"], "price_centimos": p["price_centimos"]}
        for p in TOKEN_PACKS
    ]


@router.post("/checkout", response_model=CheckoutResponse)
async def checkout(payload: CheckoutRequest):
    if not (0 <= payload.pack_index < len(TOKEN_PACKS)):
        raise HTTPException(status_code=400, detail="Pack inválido.")
    pack = TOKEN_PACKS[payload.pack_index]

    async with AsyncSessionLocal() as db:
        session = (await db.execute(
            select(WebAuthSession).where(WebAuthSession.token == payload.session_token)
        )).scalar_one_or_none()

        expires_at = session.expires_at if session else None
        # SQLite returns naive datetimes even though the column is timezone-aware;
        # Postgres returns aware ones. Normalize before comparing so this doesn't
        # crash locally with SQLite (verified bug, not theoretical).
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if not session or expires_at < datetime.now(timezone.utc):
            logger.info("checkout rejected: expired or missing session token")
            raise HTTPException(
                status_code=401,
                detail="Sesión expirada. Volvé a iniciar sesión con Telegram.",
            )

        user = (await db.execute(
            select(User).where(User.id == session.user_id)
        )).scalar_one()
        user.email = payload.email
        await db.commit()

        # Partir display_name en nombre/apellido — ver nota del task sobre
        # que esto no está validado contra la API real todavía.
        name_parts = user.display_name.split(" ", 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else name_parts[0]

        order_number = f"web-{user.id}-{int(time.time())}"
        try:
            order = await create_order(
                amount_centimos=pack["price_centimos"],
                description=pack["label"],
                order_number=order_number,
                first_name=first_name,
                last_name=last_name,
                email=user.email,
                phone_number=user.phone_number or "",
            )
        except Exception:
            logger.error("Culqi create_order failed for user_id=%s order_number=%s", user.id, order_number, exc_info=True)
            raise HTTPException(
                status_code=502,
                detail="No se pudo iniciar el pago. Probá de nuevo.",
            )
        order_id = order["id"]
        try:
            await attach_order_metadata(order_id, {"user_id": user.id, "tokens": pack["tokens"]})
        except Exception:
            # La orden ya existe en Culqi pero quedó sin metadata (user_id/tokens).
            # El webhook de Task 6 no podría reconciliarla, así que no devolvemos
            # un 200: el frontend nunca debe llamar a Culqi.open() con esta orden.
            logger.error("Culqi attach_order_metadata failed for order_id=%s user_id=%s", order_id, user.id, exc_info=True)
            raise HTTPException(
                status_code=502,
                detail="No se pudo iniciar el pago. Probá de nuevo.",
            )
        logger.info("checkout created order_id=%s user_id=%s tokens=%s", order_id, user.id, pack["tokens"])

    return CheckoutResponse(
        order_id=order_id,
        public_key=settings.CULQI_PUBLIC_KEY,
        amount=pack["price_centimos"],
        currency="PEN",
    )

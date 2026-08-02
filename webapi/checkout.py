import time
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from bot.config import settings
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, WebAuthSession
from bot.pricing import TOKEN_PACKS
from webapi.culqi_client import create_order, attach_order_metadata

router = APIRouter()


class CheckoutRequest(BaseModel):
    session_token: str
    pack_index: int
    email: str


class CheckoutResponse(BaseModel):
    order_id: str
    public_key: str
    amount: int
    currency: str


@router.post("/checkout", response_model=CheckoutResponse)
async def checkout(payload: CheckoutRequest):
    if not (0 <= payload.pack_index < len(TOKEN_PACKS)):
        raise HTTPException(status_code=400, detail="Pack inválido.")
    pack = TOKEN_PACKS[payload.pack_index]

    async with AsyncSessionLocal() as db:
        session = (await db.execute(
            select(WebAuthSession).where(WebAuthSession.token == payload.session_token)
        )).scalar_one_or_none()
        if not session or session.expires_at < datetime.now(timezone.utc):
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
        order = await create_order(
            amount_centimos=pack["price_centimos"],
            description=pack["label"],
            order_number=order_number,
            first_name=first_name,
            last_name=last_name,
            email=user.email,
            phone_number=user.phone_number or "",
        )
        order_id = order["id"]
        try:
            await attach_order_metadata(order_id, {"user_id": user.id, "tokens": pack["tokens"]})
        except Exception:
            # La orden ya existe en Culqi pero quedó sin metadata (user_id/tokens).
            # El webhook de Task 6 no podría reconciliarla, así que no devolvemos
            # un 200: el frontend nunca debe llamar a Culqi.open() con esta orden.
            raise HTTPException(
                status_code=502,
                detail="No se pudo iniciar el pago. Probá de nuevo.",
            )

    return CheckoutResponse(
        order_id=order_id,
        public_key=settings.CULQI_PUBLIC_KEY,
        amount=pack["price_centimos"],
        currency="PEN",
    )

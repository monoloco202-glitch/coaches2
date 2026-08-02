import httpx
from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from bot.config import settings
from bot.db.connection import AsyncSessionLocal
from bot.db.models import TokenLedger, LedgerReason, User
from bot.db.ledger import credit
from webapi.culqi_client import get_order

router = APIRouter()

PAID_STATE = "paid"  # ajustar acá si el Step 1 encontró otro nombre/valor


@router.post("/webhooks/culqi")
async def culqi_webhook(request: Request):
    body = await request.json()
    order_id = body.get("data", {}).get("id") or body.get("id")
    if not order_id:
        return {"ok": True}

    order = await get_order(order_id)
    if order.get("state") != PAID_STATE:
        return {"ok": True}

    metadata = order.get("metadata") or {}
    user_id = metadata.get("user_id")
    tokens = metadata.get("tokens")
    if not user_id or not tokens:
        return {"ok": True}

    async with AsyncSessionLocal() as db:
        existing = (await db.execute(
            select(TokenLedger).where(TokenLedger.ref_id == order_id)
        )).scalar_one_or_none()
        if existing:
            return {"ok": True}

        try:
            await credit(db, user_id, tokens, LedgerReason.purchase, ref_id=order_id)
        except IntegrityError:
            # Lost the race against a concurrent delivery of the same webhook: the
            # partial unique index on (ref_id) for purchase rows rejected this insert
            # because the other delivery already committed it. Treat exactly like the
            # existing-row dedup case above — no double-credit, no second notification.
            await db.rollback()
            return {"ok": True}

        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()

    # Best-effort notification: tokens are already safely credited above regardless
    # of whether this succeeds. If it fails, a Culqi retry would hit the dedup check
    # and return early without notifying, so we must not let this raise.
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            await http.post(
                f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage",
                json={"chat_id": user.telegram_id, "text": f"✅ {tokens} tokens acreditados a tu cuenta."},
            )
    except Exception:
        pass  # Telegram notification is best-effort; credit already committed

    return {"ok": True}

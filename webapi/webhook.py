import logging
import httpx
from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from bot.config import settings
from bot.db.connection import AsyncSessionLocal
from bot.db.models import TokenLedger, LedgerReason, User
from bot.db.ledger import credit
from webapi.culqi_client import get_order

logger = logging.getLogger(__name__)

router = APIRouter()

PAID_STATE = "paid"  # ajustar acá si el Step 1 encontró otro nombre/valor


@router.post("/webhooks/culqi")
async def culqi_webhook(request: Request):
    body = await request.json()
    order_id = body.get("data", {}).get("id") or body.get("id")
    if not order_id:
        logger.info("Culqi webhook received with no order id in payload")
        return {"ok": True}

    order = await get_order(order_id)
    if order.get("state") != PAID_STATE:
        logger.info("Culqi order %s not paid yet (state=%r), ignoring", order_id, order.get("state"))
        return {"ok": True}

    metadata = order.get("metadata") or {}
    try:
        user_id = int(metadata["user_id"])
        tokens = int(metadata["tokens"])
    except (KeyError, TypeError, ValueError):
        logger.error("paid Culqi order %s has unusable metadata: %r", order_id, metadata)
        return {"ok": True}

    async with AsyncSessionLocal() as db:
        existing = (await db.execute(
            select(TokenLedger).where(
                TokenLedger.ref_id == order_id,
                TokenLedger.reason == LedgerReason.purchase,
            )
        )).scalar_one_or_none()
        if existing:
            logger.info("Culqi order %s already credited, duplicate webhook delivery", order_id)
            return {"ok": True}

        try:
            await credit(db, user_id, tokens, LedgerReason.purchase, ref_id=order_id)
        except IntegrityError:
            # IntegrityError here can come from two unrelated constraints:
            #   1. The partial unique index on (ref_id) for purchase rows — this IS a
            #      dedup hit: another delivery of THIS SAME order_id already committed.
            #   2. TokenBalance.user_id's unique constraint — credit() does a
            #      non-atomic SELECT-then-insert-or-update on TokenBalance, so two
            #      concurrent webhooks for the SAME user but DIFFERENT order_ids (e.g.
            #      two purchases within milliseconds) can both find "no balance row"
            #      and both try to INSERT one. That's a genuinely different, genuinely
            #      paid order that must still be credited — NOT a dedup case.
            # Disambiguate by re-checking whether a TokenLedger row for THIS order_id
            # now exists. If yes, this request really was the duplicate. If no, the
            # failure was the unrelated TokenBalance race — re-raise so this request
            # 500s and Culqi retries it (the retry will succeed, since by then the
            # other request's TokenBalance row already exists and credit() will just
            # UPDATE it instead of trying to INSERT).
            await db.rollback()
            existing_after_failure = (await db.execute(
                select(TokenLedger).where(
                    TokenLedger.ref_id == order_id,
                    TokenLedger.reason == LedgerReason.purchase,
                )
            )).scalar_one_or_none()
            if existing_after_failure:
                logger.info("Culqi order %s already credited (race with concurrent delivery)", order_id)
                return {"ok": True}
            raise

        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
        logger.info("credited order %s: user_id=%s tokens=%s", order_id, user_id, tokens)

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

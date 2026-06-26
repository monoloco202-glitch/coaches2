from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from telegram import Bot
from .db.models import (
    User, UserRole, Coach, Session, SessionStatus,
    Message, SenderRole, LedgerReason
)
from .db.ledger import debit


async def relay_message(
    bot: Bot,
    db: AsyncSession,
    sender_telegram_id: int,
    msg_id: int,
    text: str,
) -> dict:
    """
    Relay a proxied message. Debits tokens from client regardless of who sends.
    Returns dict: {success, reason?, tokens_remaining?}
    """
    sender_result = await db.execute(
        select(User).where(User.telegram_id == sender_telegram_id)
    )
    sender = sender_result.scalar_one_or_none()
    if not sender:
        return {"success": False, "reason": "user_not_found"}

    # Find active session (v1: one session per user)
    if sender.role == UserRole.client:
        session_q = select(Session).where(
            Session.client_id == sender.id,
            Session.status == SessionStatus.active,
        )
    else:
        session_q = select(Session).where(
            Session.coach_id == sender.id,
            Session.status == SessionStatus.active,
        )
    session = (await db.execute(session_q)).scalar_one_or_none()

    if not session:
        return {"success": False, "reason": "no_active_session"}

    # Deduplication
    existing = (await db.execute(
        select(Message).where(
            Message.session_id == session.id,
            Message.telegram_message_id == msg_id,
        )
    )).scalar_one_or_none()
    if existing:
        return {"success": False, "reason": "duplicate"}

    # Fetch coach to get price
    coach = (await db.execute(
        select(Coach).where(Coach.user_id == session.coach_id)
    )).scalar_one()

    # Debit from client
    success, new_balance = await debit(
        db,
        session.client_id,
        coach.tokens_per_message,
        LedgerReason.message,
        ref_id=str(session.id),
    )
    if not success:
        return {"success": False, "reason": "insufficient_tokens", "tokens_remaining": new_balance}

    # Determine recipient and display format
    client = (await db.execute(
        select(User).where(User.id == session.client_id)
    )).scalar_one()
    coach_user = (await db.execute(
        select(User).where(User.id == session.coach_id)
    )).scalar_one()

    if sender.role == UserRole.client:
        recipient_id = coach_user.telegram_id
        display = f"[{client.display_name}]: {text}"
        sender_role = SenderRole.client
    else:
        recipient_id = client.telegram_id
        display = f"[{coach.name}]: {text}"
        sender_role = SenderRole.coach

    # Record message
    db.add(Message(
        session_id=session.id,
        sender_role=sender_role,
        telegram_message_id=msg_id,
        tokens_charged=coach.tokens_per_message,
    ))
    await db.commit()

    await bot.send_message(chat_id=recipient_id, text=display)
    return {"success": True, "tokens_remaining": new_balance}



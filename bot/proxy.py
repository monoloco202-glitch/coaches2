from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from .config import settings
from .db.models import (
    User, UserRole, Coach, Session, SessionStatus,
    Message, SenderRole, LedgerReason
)
from .db.ledger import debit
from .content_filter import contains_contact_info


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

    # Block contact-info exchange BEFORE any charge
    blocked, kind = contains_contact_info(text)
    if blocked:
        return {"success": False, "reason": "contact_info_blocked", "kind": kind}

    # Fetch coach to get price
    coach = (await db.execute(
        select(Coach).where(Coach.user_id == session.coach_id)
    )).scalar_one()

    # AI coach branch: only clients drive AI sessions
    if coach.is_ai:
        if sender.role != UserRole.client:
            return {"success": False, "reason": "ai_session_client_only"}
        return await _relay_to_ai(bot, db, session, coach, sender, msg_id, text)

    # Debit from client only when client sends
    if sender.role == UserRole.client:
        success, new_balance = await debit(
            db,
            session.client_id,
            coach.tokens_per_message,
            LedgerReason.message,
            ref_id=str(session.id),
        )
        if not success:
            return {"success": False, "reason": "insufficient_tokens", "tokens_remaining": new_balance}
    else:
        from .db.ledger import get_balance
        new_balance = await get_balance(db, session.client_id)

    # Enforce minimum message length for coaches
    if sender.role != UserRole.client and len(text) < 50:
        return {"success": False, "reason": "message_too_short"}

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
        text=text,
    ))
    await db.commit()

    await bot.send_message(chat_id=recipient_id, text=display)
    return {"success": True, "tokens_remaining": new_balance}


async def _relay_to_ai(bot, db, session, coach, sender, msg_id, text) -> dict:
    """Client message to an AI coach: debit, generate reply, send back to client."""
    from .ai_coach import generate_reply

    # Debit client (client always pays for AI too)
    success, new_balance = await debit(
        db,
        session.client_id,
        coach.tokens_per_message,
        LedgerReason.message,
        ref_id=str(session.id),
    )
    if not success:
        return {"success": False, "reason": "insufficient_tokens", "tokens_remaining": new_balance}

    client = (await db.execute(
        select(User).where(User.id == session.client_id)
    )).scalar_one()

    # Build conversation history from stored message text
    past = (await db.execute(
        select(Message)
        .where(Message.session_id == session.id)
        .order_by(Message.id)
    )).scalars().all()
    history = [
        {
            "role": "user" if m.sender_role == SenderRole.client else "assistant",
            "content": m.text,
        }
        for m in past if m.text
    ]

    # Record the client's incoming message
    db.add(Message(
        session_id=session.id,
        sender_role=SenderRole.client,
        telegram_message_id=msg_id,
        tokens_charged=coach.tokens_per_message,
        text=text,
    ))
    await db.commit()

    # Generate AI reply
    reply = await generate_reply(coach.ai_persona or "", history, text)

    # Record AI reply (no charge attributed separately; client already paid)
    ai_msg = Message(
        session_id=session.id,
        sender_role=SenderRole.coach,
        telegram_message_id=-msg_id,  # synthetic id, negative to avoid collision
        tokens_charged=0,
        text=reply,
    )
    db.add(ai_msg)
    await db.commit()
    await db.refresh(ai_msg)

    # Offer voice playback on demand (pay-per-use TTS)
    markup = None
    if settings.ELEVENLABS_API_KEY:
        markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🔊 Escuchar", callback_data=f"tts:{ai_msg.id}")]]
        )

    await bot.send_message(
        chat_id=client.telegram_id,
        text=f"[{coach.name}]: {reply}",
        reply_markup=markup,
    )
    return {"success": True, "tokens_remaining": new_balance}



import httpx
from telegram import Update
from telegram.ext import (
    ContextTypes, CommandHandler, MessageHandler,
    ConversationHandler, filters
)
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, UserRole, Coach, CoachStatus, Session, SessionStatus
from bot.config import settings

COACH_NAME, COACH_BIO, COACH_PHOTO, COACH_PRICE = range(10, 14)
ACCEPT_SESSION = "accept_session"
REJECT_SESSION = "reject_session"


async def registrar_coach(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()
        if not user or user.role != UserRole.coach:
            await update.message.reply_text("Solo coaches pueden usar este comando.")
            return ConversationHandler.END
        existing = (await db.execute(
            select(Coach).where(Coach.user_id == user.id)
        )).scalar_one_or_none()
        if existing:
            await update.message.reply_text("Ya tenés un perfil registrado.")
            return ConversationHandler.END

    await update.message.reply_text("¿Cuál es tu nombre de coach? (el que verán los clientes)")
    return COACH_NAME


async def coach_name(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data["coach_name"] = update.message.text.strip()
    await update.message.reply_text("Escribí tu bio (máx 300 caracteres):")
    return COACH_BIO


async def coach_bio(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    bio = update.message.text.strip()
    if len(bio) > 300:
        await update.message.reply_text("Bio muy larga, máx 300 caracteres:")
        return COACH_BIO
    ctx.user_data["coach_bio"] = bio
    await update.message.reply_text("Enviá tu foto de perfil (o /saltar para omitir):")
    return COACH_PHOTO


async def coach_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data["coach_photo"] = update.message.photo[-1].file_id
    await update.message.reply_text("¿Cuántos tokens cobrás por mensaje? (número entero):")
    return COACH_PRICE


async def coach_photo_skip(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data["coach_photo"] = None
    await update.message.reply_text("¿Cuántos tokens cobrás por mensaje? (número entero):")
    return COACH_PRICE


async def coach_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        price = int(update.message.text.strip())
        if price < 1:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Ingresá un número entero positivo:")
        return COACH_PRICE

    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one()
        coach = Coach(
            user_id=user.id,
            name=ctx.user_data["coach_name"],
            bio=ctx.user_data["coach_bio"],
            photo_file_id=ctx.user_data.get("coach_photo"),
            tokens_per_message=price,
            status=CoachStatus.pending,
        )
        db.add(coach)
        await db.commit()

    await update.message.reply_text(
        "Perfil enviado para aprobación. Te notificamos cuando el admin lo revise."
    )

    # Notify admin via n8n (best-effort, don't fail registration if n8n is down)
    try:
        async with httpx.AsyncClient() as client:
            await client.post(
                f"{settings.N8N_BASE_URL}/webhook/coach-pending",
                json={"coach_name": ctx.user_data["coach_name"], "telegram_id": tg_id},
            )
    except Exception:
        pass  # n8n notification is best-effort

    return ConversationHandler.END


async def handle_session_request(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Coach accepts or rejects a session request."""
    query = update.callback_query
    await query.answer()
    data = query.data  # "accept_session:SESSION_ID" or "reject_session:SESSION_ID"
    action, session_id = data.split(":")
    session_id = int(session_id)

    async with AsyncSessionLocal() as db:
        session = (await db.execute(
            select(Session).where(Session.id == session_id)
        )).scalar_one_or_none()
        if not session:
            await query.edit_message_text("Sesión no encontrada.")
            return

        client = (await db.execute(
            select(User).where(User.id == session.client_id)
        )).scalar_one()

        if action == REJECT_SESSION:
            session.status = SessionStatus.closed
            await db.commit()
            await query.edit_message_text("Sesión rechazada.")
            await ctx.bot.send_message(
                chat_id=client.telegram_id,
                text="El coach no está disponible ahora. Intentá con otro coach."
            )
            return

        # Accept path
        session.status = SessionStatus.active
        await db.commit()
        await query.edit_message_text(f"Sesión aceptada con {client.display_name}. Podés empezar a escribir.")
        await ctx.bot.send_message(
            chat_id=client.telegram_id,
            text="¡El coach aceptó! Podés empezar a escribir. Cada mensaje que el coach te envíe consume tokens."
        )


def build_coach_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("registrar_coach", registrar_coach)],
        states={
            COACH_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, coach_name)],
            COACH_BIO: [MessageHandler(filters.TEXT & ~filters.COMMAND, coach_bio)],
            COACH_PHOTO: [
                MessageHandler(filters.PHOTO, coach_photo),
                CommandHandler("saltar", coach_photo_skip),
            ],
            COACH_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, coach_price)],
        },
        fallbacks=[CommandHandler("cancel", lambda u, c: ConversationHandler.END)],
    )

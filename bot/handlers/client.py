from datetime import datetime, timezone
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, CommandHandler, CallbackQueryHandler
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, UserRole, Coach, CoachStatus, Session, SessionStatus
from bot.db.ledger import get_balance
from bot.payments.stripe import create_checkout_session

TOKEN_PACKS = [
    {"label": "100 tokens — S/20", "tokens": 100, "price_centimos": 2000},
    {"label": "500 tokens — S/75", "tokens": 500, "price_centimos": 7500},
    {"label": "1000 tokens — S/130", "tokens": 1000, "price_centimos": 13000},
]


async def coaches(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    async with AsyncSessionLocal() as db:
        approved = (await db.execute(
            select(Coach).where(Coach.status == CoachStatus.approved)
        )).scalars().all()

    if not approved:
        await update.message.reply_text("No hay coaches disponibles todavía.")
        return

    for coach in approved:
        tag = " 🤖 _Coach IA_" if coach.is_ai else ""
        caption = f"*{coach.name}*{tag}\n{coach.bio}\n\nPrecio: {coach.tokens_per_message} tokens/mensaje"
        btn_label = f"Chatear con {coach.name}" if coach.is_ai else f"Contactar a {coach.name}"
        keyboard = [[InlineKeyboardButton(
            btn_label,
            callback_data=f"req_session:{coach.id}"
        )]]
        if coach.photo_file_id:
            await update.message.reply_photo(
                photo=coach.photo_file_id,
                caption=caption,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        else:
            await update.message.reply_text(
                caption,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )


async def request_session(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    coach_id = int(query.data.split(":")[1])
    tg_id = update.effective_user.id

    async with AsyncSessionLocal() as db:
        client = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()
        if not client or client.role != UserRole.client:
            await query.edit_message_text("Solo clientes pueden solicitar sesiones.")
            return

        existing = (await db.execute(
            select(Session).where(
                Session.client_id == client.id,
                Session.status == SessionStatus.active,
            )
        )).scalar_one_or_none()
        if existing:
            await query.edit_message_text("Ya tenés una sesión activa. Usá /cerrar primero.")
            return

        coach = (await db.execute(
            select(Coach).where(Coach.id == coach_id)
        )).scalar_one_or_none()
        if not coach or coach.status != CoachStatus.approved:
            await query.edit_message_text("Coach no disponible.")
            return

        coach_user = (await db.execute(
            select(User).where(User.id == coach.user_id)
        )).scalar_one()

        # AI coach: auto-activate, no human accept step
        is_ai = coach.is_ai
        coach_name = coach.name
        status = SessionStatus.active if is_ai else SessionStatus.closed
        session = Session(client_id=client.id, coach_id=coach_user.id, status=status)
        db.add(session)
        await db.commit()
        await db.refresh(session)

    if is_ai:
        await query.edit_message_text(
            f"Sesión iniciada con {coach_name} 🤖. Escribí tu mensaje y te responde al toque."
        )
        return

    keyboard = [[
        InlineKeyboardButton("Aceptar", callback_data=f"accept_session:{session.id}"),
        InlineKeyboardButton("Rechazar", callback_data=f"reject_session:{session.id}"),
    ]]
    await ctx.bot.send_message(
        chat_id=coach_user.telegram_id,
        text=f"Nueva solicitud de sesión de {client.display_name}.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    await query.edit_message_text("Solicitud enviada. Esperá la respuesta del coach.")


async def comprar(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [InlineKeyboardButton(pack["label"], callback_data=f"buy:{i}")]
        for i, pack in enumerate(TOKEN_PACKS)
    ]
    await update.message.reply_text(
        "Elegí un pack de tokens:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def buy_pack(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    pack_idx = int(query.data.split(":")[1])
    pack = TOKEN_PACKS[pack_idx]
    tg_id = update.effective_user.id

    url = await create_checkout_session(
        user_telegram_id=tg_id,
        tokens=pack["tokens"],
        price_cents=pack["price_cents"],
    )
    await query.edit_message_text(
        f"Pagá {pack['label']}:\n{url}\n\nTokens se acreditan automáticamente al confirmar el pago."
    )


async def saldo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()
        if not user:
            await update.message.reply_text("Usá /start primero.")
            return
        balance = await get_balance(db, user.id)
    await update.message.reply_text(f"Tenés {balance} tokens. Usá /comprar para cargar más.")


async def sesion(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()
        if not user:
            await update.message.reply_text("Usá /start primero.")
            return
        if user.role == UserRole.client:
            session = (await db.execute(
                select(Session).where(Session.client_id == user.id, Session.status == SessionStatus.active)
            )).scalar_one_or_none()
        else:
            session = (await db.execute(
                select(Session).where(Session.coach_id == user.id, Session.status == SessionStatus.active)
            )).scalar_one_or_none()
        if not session:
            await update.message.reply_text("No tenés sesión activa. Usá /coaches para empezar.")
            return
        coach = (await db.execute(
            select(Coach).where(Coach.user_id == session.coach_id)
        )).scalar_one_or_none()
        name = coach.name if coach else "coach"
    await update.message.reply_text(f"Sesión activa con {name}. Usá /cerrar para terminar.")


async def cerrar(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()
        if not user:
            await update.message.reply_text("Usuario no encontrado.")
            return

        if user.role == UserRole.client:
            session = (await db.execute(
                select(Session).where(
                    Session.client_id == user.id,
                    Session.status == SessionStatus.active,
                )
            )).scalar_one_or_none()
        else:
            session = (await db.execute(
                select(Session).where(
                    Session.coach_id == user.id,
                    Session.status == SessionStatus.active,
                )
            )).scalar_one_or_none()

        if not session:
            await update.message.reply_text("No tenés sesión activa.")
            return

        session.status = SessionStatus.closed
        session.closed_at = datetime.now(timezone.utc)

        other_id = session.coach_id if user.role == UserRole.client else session.client_id
        other = (await db.execute(
            select(User).where(User.id == other_id)
        )).scalar_one()
        await db.commit()

    await update.message.reply_text("Sesión cerrada.")
    await ctx.bot.send_message(
        chat_id=other.telegram_id,
        text=f"{user.display_name} cerró la sesión."
    )


def build_client_handlers():
    return [
        CommandHandler("coaches", coaches),
        CommandHandler("comprar", comprar),
        CommandHandler("saldo", saldo),
        CommandHandler("sesion", sesion),
        CommandHandler("cerrar", cerrar),
        CallbackQueryHandler(request_session, pattern=r"^req_session:"),
        CallbackQueryHandler(buy_pack, pattern=r"^buy:"),
    ]

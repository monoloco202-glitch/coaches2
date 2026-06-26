from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ContextTypes, CommandHandler, CallbackQueryHandler,
    MessageHandler, ConversationHandler, filters
)
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, UserRole

CHOOSE_ROLE, ENTER_NAME = range(2)


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()

    if existing:
        await update.message.reply_text(
            f"Bienvenido de vuelta, {existing.display_name}."
        )
        return ConversationHandler.END

    keyboard = [
        [
            InlineKeyboardButton("Soy cliente", callback_data="role_client"),
            InlineKeyboardButton("Soy coach", callback_data="role_coach"),
        ]
    ]
    await update.message.reply_text(
        "Bienvenido. ¿Cuál es tu rol?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return CHOOSE_ROLE


async def choose_role(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    ctx.user_data["role"] = (
        UserRole.client if query.data == "role_client" else UserRole.coach
    )
    await query.edit_message_text("¿Cómo querés que te llamen?")
    return ENTER_NAME


async def enter_name(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    display_name = update.message.text.strip()
    if len(display_name) < 2 or len(display_name) > 40:
        await update.message.reply_text("Nombre debe tener entre 2 y 40 caracteres. Intentá de nuevo.")
        return ENTER_NAME

    tg_user = update.effective_user
    role = ctx.user_data["role"]

    async with AsyncSessionLocal() as db:
        user = User(
            telegram_id=tg_user.id,
            role=role,
            username=tg_user.username,
            display_name=display_name,
        )
        db.add(user)
        await db.commit()

    role_label = "cliente" if role == UserRole.client else "coach"
    await update.message.reply_text(
        f"Registrado como {role_label} con el nombre '{display_name}'.\n"
        + ("Usá /coaches para ver coaches disponibles." if role == UserRole.client
           else "Usá /registrar_coach para completar tu perfil.")
    )
    return ConversationHandler.END


async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Cancelado.")
    return ConversationHandler.END


def build_start_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            CHOOSE_ROLE: [CallbackQueryHandler(choose_role, pattern="^role_")],
            ENTER_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_name)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

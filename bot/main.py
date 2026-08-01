import asyncio
import logging
from telegram.ext import Application, MessageHandler, filters, CallbackQueryHandler
from bot.config import settings
from bot.db.connection import create_tables
from bot.handlers.start import build_start_handler
from bot.handlers.coach import build_coach_handler, handle_session_request
from bot.handlers.admin import build_admin_handlers
from bot.handlers.client import build_client_handlers
from bot.handlers.help import build_help_handler, setup_commands
from bot.handlers.voice import build_voice_handler
from bot.proxy import relay_message

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def proxy_handler(update, ctx):
    """Route all plain text messages through the proxy engine."""
    from bot.db.connection import AsyncSessionLocal
    if not update.message or not update.message.text:
        return
    async with AsyncSessionLocal() as db:
        result = await relay_message(
            ctx.bot,
            db,
            sender_telegram_id=update.effective_user.id,
            msg_id=update.message.message_id,
            text=update.message.text,
        )
    if not result["success"]:
        reason = result.get("reason")
        if reason == "insufficient_tokens":
            await update.message.reply_text(
                f"Sin tokens. Tokens restantes: {result.get('tokens_remaining', 0)}. Usá /comprar."
            )
        elif reason == "no_active_session":
            await update.message.reply_text("No tenés sesión activa.")
        elif reason == "message_too_short":
            await update.message.reply_text("Mensaje muy corto. Escribí al menos 50 caracteres para asegurar calidad.")
        elif reason == "contact_info_blocked":
            await update.message.reply_text(
                "Mensaje bloqueado. No está permitido intercambiar números, redes sociales, "
                "links ni datos de contacto. Toda la comunicación es a través del bot."
            )
        elif reason == "ai_session_client_only":
            await update.message.reply_text("Esta es una sesión con un coach IA.")


def main():
    app = Application.builder().token(settings.BOT_TOKEN).build()

    app.add_handler(build_start_handler())
    app.add_handler(build_coach_handler())

    for h in build_admin_handlers():
        app.add_handler(h)

    for h in build_client_handlers():
        app.add_handler(h)

    app.add_handler(CallbackQueryHandler(
        handle_session_request, pattern=r"^(accept|reject)_session:"
    ))

    app.add_handler(build_voice_handler())

    app.add_handler(build_help_handler())

    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, proxy_handler
    ))

    async def post_init(application):
        await create_tables()
        await setup_commands(application)
        logger.info("Tables ready. Bot starting.")

    app.post_init = post_init
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

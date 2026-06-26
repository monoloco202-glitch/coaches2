from telegram import Update, BotCommand, BotCommandScopeChat
from telegram.ext import ContextTypes, CommandHandler
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, UserRole
from bot.config import settings

HELP_CLIENT = """Comandos disponibles:

/coaches — Ver lista de coaches disponibles
/sesion — Ver tu sesión activa
/cerrar — Cerrar sesión con el coach
/comprar — Comprar tokens
/saldo — Ver tus tokens disponibles
/help — Mostrar esta ayuda

Mientras tenés una sesión activa, todo lo que escribas se envía al coach."""

HELP_COACH = """Comandos disponibles:

/registrar_coach — Completar o actualizar tu perfil
/sesion — Ver tu sesión activa
/cerrar — Cerrar sesión con el cliente
/help — Mostrar esta ayuda

Mientras tenés una sesión activa, todo lo que escribas se envía al cliente.
Mínimo 50 caracteres por mensaje."""

HELP_ADMIN = """Comandos de admin:

/pendientes — Ver coaches esperando aprobación
/aprobar <telegram_id> — Aprobar un coach
/rechazar <telegram_id> — Rechazar un coach
/suspender <telegram_id> — Suspender un coach activo
/reporte — Ver tokens facturados por coach
/help — Mostrar esta ayuda"""

HELP_DEFAULT = """Bienvenido al bot de coaching.

/start — Registrarte como cliente o coach
/help — Mostrar esta ayuda"""


async def help_command(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    tg_id = update.effective_user.id
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == tg_id)
        )).scalar_one_or_none()

    if not user:
        await update.message.reply_text(HELP_DEFAULT)
        return

    if user.role == UserRole.admin or tg_id == settings.ADMIN_TELEGRAM_ID:
        await update.message.reply_text(HELP_ADMIN)
    elif user.role == UserRole.coach:
        await update.message.reply_text(HELP_COACH)
    else:
        await update.message.reply_text(HELP_CLIENT)


async def setup_commands(app) -> None:
    """Set command menu per role using BotCommandScopeChat for admin, default for others."""
    # Default (clientes y no registrados)
    await app.bot.set_my_commands([
        BotCommand("start", "Registrarte"),
        BotCommand("coaches", "Ver coaches disponibles"),
        BotCommand("comprar", "Comprar tokens"),
        BotCommand("saldo", "Ver tus tokens"),
        BotCommand("sesion", "Ver sesión activa"),
        BotCommand("cerrar", "Cerrar sesión"),
        BotCommand("help", "Ayuda"),
    ])

    # Admin — scope específico por chat_id
    await app.bot.set_my_commands(
        commands=[
            BotCommand("pendientes", "Coaches pendientes de aprobación"),
            BotCommand("aprobar", "Aprobar coach: /aprobar <telegram_id>"),
            BotCommand("rechazar", "Rechazar coach: /rechazar <telegram_id>"),
            BotCommand("suspender", "Suspender coach: /suspender <telegram_id>"),
            BotCommand("reporte", "Reporte de tokens por coach"),
            BotCommand("help", "Ayuda"),
        ],
        scope=BotCommandScopeChat(chat_id=settings.ADMIN_TELEGRAM_ID),
    )


def build_help_handler():
    return CommandHandler("help", help_command)

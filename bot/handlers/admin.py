from datetime import datetime, timezone
from telegram import Update
from telegram.ext import ContextTypes, CommandHandler
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, UserRole, Coach, CoachStatus, Session, SessionStatus
from bot.config import settings


def admin_only(func):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if update.effective_user.id != settings.ADMIN_TELEGRAM_ID:
            await update.message.reply_text("Sin acceso.")
            return
        return await func(update, ctx)
    return wrapper


@admin_only
async def aprobar(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Usage: /aprobar <telegram_id_del_coach>"""
    if not ctx.args:
        await update.message.reply_text("Uso: /aprobar <telegram_id>")
        return

    try:
        target_tg_id = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("telegram_id debe ser número.")
        return

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == target_tg_id)
        )).scalar_one_or_none()
        if not user:
            await update.message.reply_text("Usuario no encontrado.")
            return

        coach = (await db.execute(
            select(Coach).where(Coach.user_id == user.id)
        )).scalar_one_or_none()
        if not coach:
            await update.message.reply_text("No tiene perfil de coach.")
            return

        admin = (await db.execute(
            select(User).where(User.telegram_id == settings.ADMIN_TELEGRAM_ID)
        )).scalar_one()

        coach.status = CoachStatus.approved
        coach.approved_at = datetime.now(timezone.utc)
        coach.approved_by = admin.id
        await db.commit()

    await update.message.reply_text(f"Coach {coach.name} aprobado.")
    await ctx.bot.send_message(
        chat_id=target_tg_id,
        text="Tu perfil fue aprobado. Los clientes ya pueden contactarte."
    )


@admin_only
async def rechazar(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Usage: /rechazar <telegram_id_del_coach>"""
    if not ctx.args:
        await update.message.reply_text("Uso: /rechazar <telegram_id>")
        return
    try:
        target_tg_id = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("telegram_id debe ser número.")
        return

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == target_tg_id)
        )).scalar_one_or_none()
        if not user:
            await update.message.reply_text("Usuario no encontrado.")
            return
        coach = (await db.execute(
            select(Coach).where(Coach.user_id == user.id)
        )).scalar_one_or_none()
        if not coach:
            await update.message.reply_text("No tiene perfil de coach.")
            return
        coach.status = CoachStatus.suspended
        await db.commit()

    await update.message.reply_text(f"Coach {coach.name} rechazado/suspendido.")
    await ctx.bot.send_message(chat_id=target_tg_id, text="Tu perfil fue rechazado.")


@admin_only
async def suspender(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Usage: /suspender <telegram_id_del_coach> — suspends and closes active sessions"""
    if not ctx.args:
        await update.message.reply_text("Uso: /suspender <telegram_id>")
        return
    try:
        target_tg_id = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("telegram_id debe ser número.")
        return

    client_telegram_ids = []
    coach_name_str = ""

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == target_tg_id)
        )).scalar_one_or_none()
        if not user:
            await update.message.reply_text("Usuario no encontrado.")
            return
        coach = (await db.execute(
            select(Coach).where(Coach.user_id == user.id)
        )).scalar_one_or_none()
        if not coach:
            await update.message.reply_text("No tiene perfil de coach.")
            return

        coach_name_str = coach.name
        coach.status = CoachStatus.suspended
        active_sessions = (await db.execute(
            select(Session).where(
                Session.coach_id == user.id,
                Session.status == SessionStatus.active,
            )
        )).scalars().all()

        for session in active_sessions:
            session.status = SessionStatus.closed
            client = (await db.execute(
                select(User).where(User.id == session.client_id)
            )).scalar_one()
            client_telegram_ids.append(client.telegram_id)

        await db.commit()

    # Send notifications AFTER commit — DB is already updated regardless of Telegram failures
    for tg_id in client_telegram_ids:
        await ctx.bot.send_message(
            chat_id=tg_id,
            text="Tu sesión fue cerrada porque el coach fue suspendido."
        )

    await update.message.reply_text(f"Coach {coach_name_str} suspendido. {len(client_telegram_ids)} sesiones cerradas.")


@admin_only
async def pendientes(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Coach, User)
            .join(User, Coach.user_id == User.id)
            .where(Coach.status == CoachStatus.pending)
        )).all()

    if not rows:
        await update.message.reply_text("No hay coaches pendientes.")
        return

    lines = ["Coaches pendientes de aprobación:\n"]
    for coach, user in rows:
        lines.append(
            f"• {coach.name} — /aprobar {user.telegram_id} | /rechazar {user.telegram_id}\n"
            f"  Bio: {coach.bio[:80]}{'...' if len(coach.bio) > 80 else ''}\n"
            f"  Precio: {coach.tokens_per_message} tokens/msg"
        )
    await update.message.reply_text("\n".join(lines))


def build_admin_handlers():
    return [
        CommandHandler("aprobar", aprobar),
        CommandHandler("rechazar", rechazar),
        CommandHandler("suspender", suspender),
        CommandHandler("pendientes", pendientes),
    ]

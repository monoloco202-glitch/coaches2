import io
from telegram import Update
from telegram.ext import ContextTypes, CallbackQueryHandler
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import Message, Session, Coach
from bot.tts import synth


async def handle_tts(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    msg_id = int(query.data.split(":")[1])

    async with AsyncSessionLocal() as db:
        msg = (await db.execute(
            select(Message).where(Message.id == msg_id)
        )).scalar_one_or_none()
        if not msg or not msg.text:
            await query.answer("No disponible.", show_alert=True)
            return
        session = (await db.execute(
            select(Session).where(Session.id == msg.session_id)
        )).scalar_one()
        coach = (await db.execute(
            select(Coach).where(Coach.user_id == session.coach_id)
        )).scalar_one_or_none()
        text = msg.text
        voice_id = coach.voice_id if coach else None

    await query.answer("Generando audio…")
    try:
        audio, is_ogg = await synth(text, voice_id)
    except Exception:
        await query.answer("No se pudo generar el audio.", show_alert=True)
        return

    bio = io.BytesIO(audio)
    if is_ogg:
        bio.name = "voz.ogg"
        await ctx.bot.send_voice(chat_id=query.message.chat_id, voice=bio)
    else:
        bio.name = "voz.mp3"
        await ctx.bot.send_audio(chat_id=query.message.chat_id, audio=bio)


def build_voice_handler():
    return CallbackQueryHandler(handle_tts, pattern=r"^tts:")

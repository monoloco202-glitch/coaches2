"""Seed AI coaches with presentation cards. Idempotent: skips coaches that already exist by name."""
import asyncio
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal, create_tables
from bot.db.models import User, UserRole, Coach, CoachStatus
from datetime import datetime, timezone

# telegram_id negativos para coaches IA (nunca colisionan con IDs reales de Telegram)
AI_COACHES = [
    {
        "telegram_id": -1001,
        "name": "Leo",
        "voice_id": "pNInz6obpgDQGcFmaJgB",  # Adam
        "bio": (
            "Especialista en confianza y primer acercamiento. Te ayudo a romper el hielo, "
            "vencer la ansiedad de abordar y proyectar seguridad real desde el primer mensaje."
        ),
        "tokens_per_message": 15,
        "persona": (
            "Te llamás Leo. Sos directo, energético y motivador. Tu especialidad es la confianza "
            "y el primer acercamiento. Empujás al cliente a la acción pero sin que se sienta falso. "
            "Usás ejemplos concretos de qué decir y cómo. Tono de hermano mayor canchero."
        ),
    },
    {
        "telegram_id": -1002,
        "name": "Marco",
        "voice_id": "ErXwobaYiN019PkySvjV",  # Antoni
        "bio": (
            "Coach de conversación y citas. Texteo, mantener el interés, planear citas que generen "
            "conexión real. Si no sabés qué responder o cómo seguir una charla, soy tu coach."
        ),
        "tokens_per_message": 15,
        "persona": (
            "Te llamás Marco. Sos analítico y calmado, experto en conversación y citas. Ayudás con "
            "qué textear, cómo mantener una charla interesante y cómo planear citas memorables. "
            "Das estructura: te explico el por qué detrás de cada consejo. Tono de mentor paciente."
        ),
    },
    {
        "telegram_id": -1003,
        "name": "Dana",
        "voice_id": "21m00Tcm4TlvDq8ikWAM",  # Rachel
        "bio": (
            "Perspectiva femenina. Te explico qué buscan realmente las mujeres, cómo te perciben y "
            "qué errores comunes te están costando matches. Feedback honesto desde el otro lado."
        ),
        "tokens_per_message": 18,
        "persona": (
            "Te llamás Dana. Das la perspectiva femenina con honestidad y calidez. Explicás cómo "
            "perciben las mujeres ciertos comportamientos, qué genera atracción genuina y qué "
            "espanta. Sos empática pero directa, no endulzás la verdad. Tono de amiga que te dice "
            "lo que nadie se anima a decirte."
        ),
    },
]


async def main():
    await create_tables()
    async with AsyncSessionLocal() as db:
        for spec in AI_COACHES:
            existing_coach = (await db.execute(
                select(Coach).where(Coach.name == spec["name"], Coach.is_ai == True)
            )).scalar_one_or_none()
            if existing_coach:
                print(f"[skip] {spec['name']} ya existe")
                continue

            user = (await db.execute(
                select(User).where(User.telegram_id == spec["telegram_id"])
            )).scalar_one_or_none()
            if not user:
                user = User(
                    telegram_id=spec["telegram_id"],
                    role=UserRole.coach,
                    username=None,
                    display_name=spec["name"],
                )
                db.add(user)
                await db.flush()

            coach = Coach(
                user_id=user.id,
                name=spec["name"],
                bio=spec["bio"],
                photo_file_id=None,
                tokens_per_message=spec["tokens_per_message"],
                status=CoachStatus.approved,
                approved_at=datetime.now(timezone.utc),
                is_ai=True,
                ai_persona=spec["persona"],
                voice_id=spec.get("voice_id"),
            )
            db.add(coach)
            print(f"[add]  {spec['name']} (IA) — {spec['tokens_per_message']} tokens/msg")
        await db.commit()
    print("Seed completo.")


if __name__ == "__main__":
    asyncio.run(main())

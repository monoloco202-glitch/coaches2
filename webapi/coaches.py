from fastapi import APIRouter
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import Coach, CoachStatus

router = APIRouter()


@router.get("/coaches")
async def list_coaches():
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Coach).where(Coach.status == CoachStatus.approved)
        )).scalars().all()

    return [
        {
            "id": c.id,
            "nombre": c.name,
            "enfoque": c.bio,
            "precio_por_token": c.tokens_per_message,
            "avatar_url": None,
            "estado": "disponible",
        }
        for c in rows
    ]

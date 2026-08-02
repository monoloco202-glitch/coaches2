import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from bot.config import settings
from webapi.coaches import router as coaches_router
from webapi.telegram_auth import router as telegram_auth_router
from webapi.checkout import router as checkout_router
from webapi.webhook import router as webhook_router

logging.basicConfig(level=logging.INFO)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.WEBSITE_URL.rstrip("/")] if settings.WEBSITE_URL else ["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(coaches_router, prefix="/api")
app.include_router(telegram_auth_router, prefix="/api")
app.include_router(checkout_router, prefix="/api")
app.include_router(webhook_router, prefix="/api")

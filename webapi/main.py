from fastapi import FastAPI
from webapi.coaches import router as coaches_router
from webapi.telegram_auth import router as telegram_auth_router

app = FastAPI()
app.include_router(coaches_router, prefix="/api")
app.include_router(telegram_auth_router, prefix="/api")

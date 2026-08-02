from fastapi import FastAPI
from webapi.coaches import router as coaches_router

app = FastAPI()
app.include_router(coaches_router, prefix="/api")

from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    BOT_TOKEN: str
    DATABASE_URL: str
    STRIPE_SECRET_KEY: str
    STRIPE_WEBHOOK_SECRET: str
    ADMIN_TELEGRAM_ID: int
    N8N_BASE_URL: str

    class Config:
        env_file = ".env"

settings = Settings()

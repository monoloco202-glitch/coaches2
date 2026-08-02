from pydantic_settings import BaseSettings
from pydantic import ConfigDict


class Settings(BaseSettings):
    BOT_TOKEN: str
    DATABASE_URL: str
    CULQI_SECRET_KEY: str = ""
    CULQI_PUBLIC_KEY: str = ""
    WEBSITE_URL: str = ""
    ADMIN_TELEGRAM_ID: int
    N8N_BASE_URL: str
    BOT_USERNAME: str
    ANTHROPIC_API_KEY: str = ""
    AI_MODEL: str = "claude-haiku-4-5-20251001"
    ELEVENLABS_API_KEY: str = ""

    model_config = ConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()

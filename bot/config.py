from pydantic_settings import BaseSettings
from pydantic import ConfigDict


class Settings(BaseSettings):
    BOT_TOKEN: str
    DATABASE_URL: str
    CULQI_SECRET_KEY: str = ""
    ADMIN_TELEGRAM_ID: int
    N8N_BASE_URL: str
    BOT_USERNAME: str

    model_config = ConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()

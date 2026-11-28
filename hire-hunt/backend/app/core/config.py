from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore")
    app_name: str = "HireHunt AI"
    app_env: str = "development"
    debug: bool = True
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://hirehunt:hirehunt_dev_password@localhost:5432/hirehunt"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    tavily_api_key: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: str = "http://localhost:5173"
    timezone: str = "Asia/Kolkata"
    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

@lru_cache
def get_settings() -> Settings: return Settings()
settings = get_settings()

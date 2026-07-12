from functools import lru_cache
from typing import Literal
import os 
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

load_dotenv()  # Load environment variables from .env file


class Settings(BaseSettings):
    app_name: str = "HobbyFi AI Copilot"
    environment: Literal["local", "test", "production"] = "local"
    api_prefix: str = "/api/v1/copilot"

    jwt_secret: str = os.getenv("JWT_SECRET","qwertyuio")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    database_url: str = os.getenv("DATABASE_URL","postgresql+asyncpg://postgres:postgres@localhost:5432/hobbyfi")
    redis_url: str = os.getenv("REDIS_URL","redis://localhost:6379/0")
    rabbitmq_url: str = os.getenv("RABBITMQ_URL","amqp://guest:guest@localhost/")

    mistral_api_key: str | None = os.getenv("MISTRAL_API_KEY") or os.getenv("GEMINI_API_KEY")
    mistral_model: str = os.getenv("MISTRAL_MODEL", "mistral-small-latest")

    chroma_host: str = os.getenv("CHROMA_HOST","localhost")
    chroma_port: int = int(os.getenv("CHROMA_PORT","8000"))
    chroma_collection: str = os.getenv("CHROMA_COLLECTION","hobbyfi_knowledge")

    conversation_ttl_seconds: int = 30 * 60
    plan_ttl_seconds: int = 5 * 60
    max_query_length: int = 500

    rate_limit_vendor_per_minute: int = Field(default=100, ge=1)
    rate_limit_session_per_minute: int = Field(default=50, ge=1)
    rate_limit_kb_per_minute: int = Field(default=10, ge=1)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()

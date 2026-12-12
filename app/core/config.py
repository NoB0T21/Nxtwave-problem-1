from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database & Redis
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/social_agents"
    REDIS_URL: str = "redis://localhost:6379/0"

    # Auth
    JWT_SECRET: str = "change-me-in-production-use-a-long-random-string"
    JWT_EXPIRES_MINUTES: int = 60

    # Embeddings
    OPENAI_API_KEY: str = ""
    EMBEDDING_PROVIDER: Literal["openai", "fake"] = "fake"
    EMBEDDING_MODEL: str = "text-embedding-3-small"

    # Reranking
    COHERE_API_KEY: str = ""
    RERANK_PROVIDER: Literal["cohere", "fake"] = "fake"
    COHERE_RERANK_MODEL: str = "rerank-v3.5"

    # Routing
    ROUTING_TOP_K: int = 50
    ROUTING_RERANK_THRESHOLD: float = 0.75
    ROUTING_MAX_NOTIFICATIONS: int = 5
    GLOBAL_BLOCKED_INDUSTRIES: Annotated[list[str], NoDecode] = Field(default_factory=list)
    RERANK_FALLBACK_TO_VECTOR: bool = False

    # Posts & Feedback
    POST_TTL_DAYS: int = 7
    ENGAGEMENT_WINDOW_HOURS: int = 24
    COMMENTS_RESTRICT_TO_RECIPIENTS: bool = True

    # Webhook Delivery & Security
    ALLOW_INSECURE_WEBHOOKS: bool = True
    ALLOW_PRIVATE_WEBHOOKS: bool = True
    WEBHOOK_TIMEOUT_SECONDS: int = 5
    WEBHOOK_MAX_ATTEMPTS: int = 5

    @field_validator("GLOBAL_BLOCKED_INDUSTRIES", mode="before")
    @classmethod
    def _parse_blocked_industries(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables."""

    database_url: str = Field(
        default="postgresql+psycopg://moderation:moderation@localhost:5432/moderation"
    )
    seed_dir: Path = Path("seed")
    poll_interval_seconds: float = Field(default=0.5, gt=0)
    worker_lease_seconds: int = Field(default=30, gt=0)
    worker_max_attempts: int = Field(default=5, gt=0)
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


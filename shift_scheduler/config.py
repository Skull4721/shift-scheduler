"""Runtime settings, read from environment variables (or a .env file)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="SCHEDULER_", extra="ignore")

    database_url: str = "sqlite:///./shift_scheduler.db"
    # Local time zone of the clinic; used to turn shift times into UTC for .ics.
    timezone: str = "America/Denver"
    solver_time_limit_seconds: float = 10.0
    solver_workers: int = 2
    solver_seed: int = 7
    cors_origins: list[str] = ["http://localhost:8133", "http://127.0.0.1:8133"]
    # Folder with the built React app; served at / when it exists.
    frontend_dist: str = "frontend/dist"


@lru_cache
def get_settings() -> Settings:
    return Settings()

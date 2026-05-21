"""Environment-driven configuration."""
from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "gemma4:31b-cloud"
    ollama_num_ctx: int = 8192

    strategies_dir: Path = Field(default_factory=lambda: REPO_ROOT / "strategies")
    security_master_path: Path = Field(default_factory=lambda: REPO_ROOT / "mocks" / "security_master.json")
    session_uploads_dir: Path = Field(default_factory=lambda: REPO_ROOT / "backend" / ".sessions")

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "info"

    weight_sum_tolerance: float = 0.0001


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.session_uploads_dir.mkdir(parents=True, exist_ok=True)
        _settings.strategies_dir.mkdir(parents=True, exist_ok=True)
    return _settings

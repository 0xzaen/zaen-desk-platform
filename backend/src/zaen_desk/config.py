from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./zaen.db"
    kms_master_key: str = ""
    """Base64 32-byte master key. Empty means a process-local ephemeral key (dev only)."""
    kms_key_id: str = ""
    """AWS KMS key id or ARN. When set, envelope wrapping uses AwsKms instead of LocalKms."""
    kms_key_version: str = "v1"
    session_secret: str = "dev-session-secret-change-me"
    live_trading_enabled: bool = False
    cors_origins: str = "http://localhost:5173,http://localhost:8080,http://127.0.0.1:5173"
    whop_api_key: str = ""
    whop_product_id: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    paper_stale_after_s: int = 120
    live_stale_after_s: int = 30
    min_paper_trades_for_live: int = 1
    kalshi_env: str = "production"
    """production or demo. Demo is for play money."""

    @property
    def cors_origin_list(self) -> list[str]:
        return [part.strip() for part in self.cors_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

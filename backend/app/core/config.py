"""Application configuration.

Reads settings from environment variables (and the local `.env` file when
present). We deliberately avoid `pydantic-settings` as a dependency and parse
the environment by hand so the only requirement is stdlib + pydantic.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

# backend/  (two levels up from app/core/config.py)
BACKEND_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader. Does not override variables already in the env."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv(BACKEND_DIR / ".env")


class Settings(BaseModel):
    """Typed view over the process environment."""

    # --- App ---
    app_name: str = Field(default="Crypto Trading Bot")
    environment: str = Field(default_factory=lambda: os.getenv("ENVIRONMENT", "development"))
    log_level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    api_secret: str = Field(default_factory=lambda: os.getenv("API_SECRET", ""))

    # --- Database (TimescaleDB / Postgres) ---
    database_url: str = Field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg2://postgres:postgres@localhost:5432/crypto",
        )
    )

    # --- Redis / Celery ---
    redis_url: str = Field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379/0"))

    # --- Exchange (Kraken) ---
    kraken_api_key: str = Field(default_factory=lambda: os.getenv("KRAKEN_API_KEY", ""))
    kraken_api_secret: str = Field(default_factory=lambda: os.getenv("KRAKEN_API_SECRET", ""))

    # --- Data source (CryptoCompare) ---
    # Public price/OHLCV endpoints. Used for historical backfill.
    cryptocompare_api_key: str = Field(default_factory=lambda: os.getenv("CRYPTOCOMPARE_API_KEY", ""))

    # --- Sentiment (CryptoPanic + pretrained scorer) ---
    # News feed is a rolling current feed only — no historical date-range query,
    # so backfill depth is limited to whatever the live feed still exposes.
    cryptopanic_api_key: str = Field(default_factory=lambda: os.getenv("CRYPTOPANIC_API_KEY", ""))
    # HF model id; swappable without a code change (e.g. to kk08/CryptoBERT or
    # ProsusAI/finbert) if this one underperforms in validation.
    sentiment_model_name: str = Field(
        default_factory=lambda: os.getenv("SENTIMENT_MODEL_NAME", "ElKulako/cryptobert")
    )

    # --- Trading ---
    # Master switch. When False the bot only logs intended trades (paper mode).
    live_trading: bool = Field(default_factory=lambda: os.getenv("LIVE_TRADING", "false").lower() == "true")
    base_symbol: str = Field(default_factory=lambda: os.getenv("BASE_SYMBOL", "BTC/USD"))
    timeframe: str = Field(default_factory=lambda: os.getenv("TIMEFRAME", "1d"))

    # --- Model artifacts ---
    saved_models_dir: Path = Field(default_factory=lambda: BACKEND_DIR / "saved_models")


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()


settings = get_settings()

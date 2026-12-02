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


def _float_env(name: str, default: float | None = None) -> float | None:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else default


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

    # --- Sentiment (CryptoCompare News + pretrained scorer) ---
    # Reuses cryptocompare_api_key above — same provider/key as OHLCV, no
    # separate signup. HF model id below is swappable without a code change
    # (e.g. to kk08/CryptoBERT or ProsusAI/finbert) if this one underperforms.
    sentiment_model_name: str = Field(
        default_factory=lambda: os.getenv("SENTIMENT_MODEL_NAME", "ElKulako/cryptobert")
    )
    # How far back the scheduler's daily backward-crawl job should eventually
    # reach (see app/core/scheduler.py). Default matches the earliest stored
    # candle so sentiment history can eventually cover the full backtest range.
    sentiment_backfill_start: str = Field(
        default_factory=lambda: os.getenv("SENTIMENT_BACKFILL_START", "2015-01-01")
    )
    # Off on small hosts (e.g. Render's 512 MB free tier): scoring loads torch
    # + the HF model, which won't fit. The current model doesn't use sentiment
    # features, so trading is unaffected; run the jobs from another machine.
    sentiment_jobs_enabled: bool = Field(
        default_factory=lambda: os.getenv("SENTIMENT_JOBS_ENABLED", "true").lower() == "true"
    )

    # --- Trading ---
    # Master switch. When False the bot only simulates trades (paper mode).
    # The dashboard can pause/resume the bot but can never change this.
    live_trading: bool = Field(default_factory=lambda: os.getenv("LIVE_TRADING", "false").lower() == "true")
    base_symbol: str = Field(default_factory=lambda: os.getenv("BASE_SYMBOL", "BTC/USD"))
    timeframe: str = Field(default_factory=lambda: os.getenv("TIMEFRAME", "1d"))
    # Cap on the bot's position value in USD. Paper: optional (unset = use all
    # paper cash, like the backtest). Live: required, or the bot won't trade.
    max_position_usd: float | None = Field(default_factory=lambda: _float_env("MAX_POSITION_USD"))
    # Exit when the close is this fraction below the average entry price
    # (e.g. 0.08 = 8%), whatever the signal says. Checked once per daily tick.
    # Live: required (docs/design.md: no live trading without the risk overlay).
    stop_loss_pct: float | None = Field(default_factory=lambda: _float_env("STOP_LOSS_PCT"))
    paper_starting_cash: float = Field(default_factory=lambda: _float_env("PAPER_STARTING_CASH", 10_000.0))
    # Simulated fee per paper fill. 0.4% = Kraken Pro's entry-tier taker fee.
    paper_fee: float = Field(default_factory=lambda: _float_env("PAPER_FEE", 0.004))
    # Live only: send orders with Kraken's `validate` flag, so Kraken checks
    # keys, permissions and order params without placing anything.
    kraken_validate_only: bool = Field(
        default_factory=lambda: os.getenv("KRAKEN_VALIDATE_ONLY", "false").lower() == "true"
    )

    # --- Model artifacts ---
    saved_models_dir: Path = Field(default_factory=lambda: BACKEND_DIR / "saved_models")


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()


settings = get_settings()

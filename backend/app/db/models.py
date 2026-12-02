"""ORM models.

The `candles` table is intended to become a TimescaleDB hypertable
(see migrations). Keep `(symbol, ts)` as the composite primary key so it maps
cleanly onto a hypertable partitioned on `ts`.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Candle(Base):
    """OHLCV candle for a single symbol/timeframe at a point in time."""

    __tablename__ = "candles"

    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    ts: Mapped[datetime] = mapped_column(primary_key=True)  # candle open time (UTC)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, nullable=False)


class Sentiment(Base):
    """Aggregated daily sentiment score for a symbol, from news/social text."""

    __tablename__ = "sentiment"

    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    ts: Mapped[datetime] = mapped_column(primary_key=True)  # UTC day bucket
    score: Mapped[float] = mapped_column(Float, nullable=False)  # mean daily score, -1..+1
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)  # posts aggregated that day


class Prediction(Base):
    """A model's signal for a symbol at a point in time."""

    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    ts: Mapped[datetime] = mapped_column(nullable=False, index=True)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    signal: Mapped[str] = mapped_column(String(8), nullable=False)  # BUY / SELL / HOLD
    probability: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False)

    __table_args__ = (UniqueConstraint("symbol", "ts", "model_version", name="uq_prediction"),)


class Trade(Base):
    """A trade the bot intended or executed (paper or live)."""

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    ts: Mapped[datetime] = mapped_column(nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(4), nullable=False)  # BUY / SELL
    qty: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    paper: Mapped[bool] = mapped_column(default=True)  # True = simulated, not on-exchange
    exchange_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False)
    # Added with the executor (app/trading). `ts` is the daily candle the
    # decision was made from; `created_at` is when the order was placed.
    fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)  # quote currency (USD)
    reason: Mapped[str | None] = mapped_column(String(16), nullable=True)  # signal / stop_loss

    # At most one trade per candle per mode, enforced by the DB so two backend
    # instances (e.g. overlapping during a deploy) can't both record one.
    __table_args__ = (UniqueConstraint("symbol", "ts", "paper", name="uq_trade_candle"),)


class BotState(Base):
    """Single-row switch the dashboard flips to pause/resume the bot.

    Whether the bot trades *real money* is not stored here: that's the
    LIVE_TRADING env var, so it can only be changed on the server.
    """

    __tablename__ = "bot_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # always 1
    enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(nullable=False)

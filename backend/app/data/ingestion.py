"""Market data ingestion.

Fetches OHLCV candles from the exchange and upserts them into the `candles`
table. The exchange client is stubbed for now — wire up Kraken (or `ccxt`)
in `_fetch_ohlcv`.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import Candle
from app.db.session import SessionLocal

logger = get_logger(__name__)


def _fetch_ohlcv(symbol: str, timeframe: str, since: datetime | None) -> pd.DataFrame:
    """Fetch candles from the exchange.

    Returns a DataFrame with columns: ts, open, high, low, close, volume.

    TODO: implement against Kraken's public OHLC endpoint (or `ccxt`).
    Public market data needs no API key; only trading does.
    """
    raise NotImplementedError("Exchange client not wired up yet — see ingestion._fetch_ohlcv")


def upsert_candles(symbol: str, df: pd.DataFrame) -> int:
    """Insert candles, ignoring rows that already exist (by symbol, ts)."""
    if df.empty:
        return 0

    rows = [
        {
            "symbol": symbol,
            "ts": row.ts.to_pydatetime() if hasattr(row.ts, "to_pydatetime") else row.ts,
            "open": float(row.open),
            "high": float(row.high),
            "low": float(row.low),
            "close": float(row.close),
            "volume": float(row.volume),
        }
        for row in df.itertuples(index=False)
    ]

    stmt = pg_insert(Candle).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "ts"])

    with SessionLocal() as db:
        result = db.execute(stmt)
        db.commit()
    inserted = result.rowcount or 0
    logger.info("Upserted %d/%d candles for %s", inserted, len(rows), symbol)
    return inserted


def ingest_latest(symbol: str | None = None, timeframe: str | None = None) -> int:
    """Fetch and store the most recent candles for `symbol`."""
    symbol = symbol or settings.base_symbol
    timeframe = timeframe or settings.timeframe
    logger.info("Ingesting latest %s candles for %s", timeframe, symbol)
    df = _fetch_ohlcv(symbol, timeframe, since=None)
    return upsert_candles(symbol, df)


def backfill(symbol: str, timeframe: str, start: datetime) -> int:
    """Backfill historical candles from `start` to now."""
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    logger.info("Backfilling %s %s from %s", symbol, timeframe, start.isoformat())
    df = _fetch_ohlcv(symbol, timeframe, since=start)
    return upsert_candles(symbol, df)

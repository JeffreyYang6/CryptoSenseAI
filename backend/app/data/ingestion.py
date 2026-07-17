"""Market data ingestion.

Fetches OHLCV candles from CryptoCompare and upserts them into the `candles`
table. CryptoCompare is used for historical backfill (long daily history);
live/recurring fetches will later come from Kraken (the trading venue).
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import Candle
from app.db.session import SessionLocal

logger = get_logger(__name__)

_CC_BASE = "https://min-api.cryptocompare.com/data/v2"
# CryptoCompare timeframe -> histo endpoint.
_HISTO_ENDPOINTS = {"1d": "histoday", "1h": "histohour", "1m": "histominute"}


def _parse_symbol(symbol: str) -> tuple[str, str]:
    """Split e.g. 'BTC/USD' into ('BTC', 'USD'). Defaults quote to USD."""
    base, _, quote = symbol.partition("/")
    return base.upper(), (quote or "USD").upper()


def _http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "CryptoSenseAI/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (trusted host)
        return json.loads(resp.read().decode("utf-8"))


def _fetch_ohlcv(symbol: str, timeframe: str, since: datetime | None) -> pd.DataFrame:
    """Fetch candles from CryptoCompare.

    Returns a DataFrame with columns: ts, open, high, low, close, volume
    (volume is base-asset volume, e.g. BTC), sorted ascending by ts.

    - `since` is None (live): fetch only the most recent candles.
    - `since` is set (backfill): pull full history, then keep rows >= since.
    """
    base, quote = _parse_symbol(symbol)
    endpoint = _HISTO_ENDPOINTS.get(timeframe)
    if endpoint is None:
        raise ValueError(f"Unsupported timeframe for CryptoCompare: {timeframe!r}")

    params: dict[str, str | int] = {"fsym": base, "tsym": quote}
    if since is None:
        params["limit"] = 30  # recent candles only
    else:
        params["allData"] = "true"  # full history; filtered by `since` below
    if settings.cryptocompare_api_key:
        params["api_key"] = settings.cryptocompare_api_key

    url = f"{_CC_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"
    payload = _http_get_json(url)
    if payload.get("Response") == "Error":
        raise RuntimeError(f"CryptoCompare error: {payload.get('Message')}")

    data = payload.get("Data", {}).get("Data", [])
    since_ts = int(since.timestamp()) if since is not None else None

    records = []
    for d in data:
        # CryptoCompare zero-fills candles before the asset existed — skip them.
        if d["open"] == 0 and d["high"] == 0 and d["low"] == 0 and d["close"] == 0:
            continue
        if since_ts is not None and d["time"] < since_ts:
            continue
        records.append(
            {
                "ts": datetime.fromtimestamp(d["time"], tz=timezone.utc).replace(tzinfo=None),
                "open": d["open"],
                "high": d["high"],
                "low": d["low"],
                "close": d["close"],
                "volume": d.get("volumefrom", 0.0),
            }
        )

    df = pd.DataFrame(records, columns=["ts", "open", "high", "low", "close", "volume"])
    return df.sort_values("ts").reset_index(drop=True)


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

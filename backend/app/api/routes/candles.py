"""Candle (OHLCV) read endpoints."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Candle
from app.db.session import get_db

router = APIRouter(prefix="/candles", tags=["Candles"])


def load_candles(db: Session, symbol: str, limit: int | None = None) -> pd.DataFrame:
    """Load candles for a symbol as a ts-indexed DataFrame (ascending)."""
    stmt = select(Candle).where(Candle.symbol == symbol).order_by(Candle.ts.desc())
    if limit:
        stmt = stmt.limit(limit)
    rows = db.execute(stmt).scalars().all()
    rows = list(reversed(rows))  # back to ascending
    df = pd.DataFrame(
        [
            {
                "ts": r.ts,
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "volume": r.volume,
            }
            for r in rows
        ]
    )
    if not df.empty:
        df = df.set_index("ts")
    return df


@router.get("")
def get_candles(
    symbol: str = Query(default=None),
    limit: int = Query(default=200, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> dict:
    symbol = symbol or settings.base_symbol
    df = load_candles(db, symbol, limit=limit)
    records = df.reset_index().to_dict(orient="records") if not df.empty else []
    return {"symbol": symbol, "count": len(records), "candles": records}

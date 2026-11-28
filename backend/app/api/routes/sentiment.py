"""Sentiment read endpoint + loader.

`load_sentiment` mirrors `app/api/routes/candles.py::load_candles`'s shape
exactly, so callers merge the two the same way.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.data.sentiment import find_gaps
from app.db.models import Sentiment
from app.db.session import get_db

router = APIRouter(prefix="/sentiment", tags=["Sentiment"])


def load_sentiment(db: Session, symbol: str, limit: int | None = None) -> pd.DataFrame:
    """Load daily sentiment for a symbol as a ts-indexed DataFrame (ascending).

    Columns: score, sample_size. Empty (no rows) if nothing's been ingested
    yet for this symbol.
    """
    stmt = select(Sentiment).where(Sentiment.symbol == symbol).order_by(Sentiment.ts.desc())
    if limit:
        stmt = stmt.limit(limit)
    rows = db.execute(stmt).scalars().all()
    rows = list(reversed(rows))  # back to ascending
    df = pd.DataFrame([{"ts": r.ts, "score": r.score, "sample_size": r.sample_size} for r in rows])
    if not df.empty:
        df = df.set_index("ts")
    return df


@router.get("")
def get_sentiment(
    symbol: str = Query(default=None),
    limit: int = Query(default=200, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> dict:
    symbol = symbol or settings.base_symbol
    df = load_sentiment(db, symbol, limit=limit)
    records = df.reset_index().to_dict(orient="records") if not df.empty else []
    return {"symbol": symbol, "count": len(records), "sentiment": records}


@router.get("/coverage")
def get_sentiment_coverage(
    symbol: str = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """How much history the backfill has built up, and what's still missing.

    `gaps` lists holes the scheduler's gap-filler will crawl (newest first),
    using the same rule it does, so the dashboard shows exactly what's queued.
    """
    symbol = symbol or settings.base_symbol
    days = list(db.execute(select(Sentiment.ts).where(Sentiment.symbol == symbol)).scalars())
    gaps = find_gaps(days, datetime.now(timezone.utc))
    return {
        "symbol": symbol,
        "target_start": settings.sentiment_backfill_start,
        "first": min(days) if days else None,
        "last": max(days) if days else None,
        "days": len(days),
        "gaps": [
            {"after": a, "before": b, "missing_days": (b - a).days - 1} for a, b in gaps
        ],
    }

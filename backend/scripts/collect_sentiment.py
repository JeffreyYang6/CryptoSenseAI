"""Daily sentiment collection outside the backend.

Run by .github/workflows/collect-sentiment.yml, because the Render free tier
has too little memory for torch and runs with SENTIMENT_JOBS_ENABLED=false.
Does the same work as the backend's sentiment jobs (app/core/scheduler.py):
store yesterday's news, fill holes in the stored range, then page further
back toward SENTIMENT_BACKFILL_START until CryptoCompare's rate limit stops
it. Each step stores what it finishes, so a failure loses nothing earlier.

Don't run it at the same time as a backend with sentiment jobs on: both
spend the same rate limit.

Usage:
    python -m scripts.collect_sentiment
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.core.config import settings
from app.core.logging import get_logger
from app.data.sentiment import backfill, fill_gaps, ingest_latest
from app.db.models import Sentiment
from app.db.session import SessionLocal

logger = get_logger(__name__)


def main() -> int:
    symbol = settings.base_symbol
    start = datetime.fromisoformat(settings.sentiment_backfill_start).replace(tzinfo=timezone.utc)
    steps = [
        ("yesterday", lambda: ingest_latest(symbol)),
        ("gap fill", lambda: fill_gaps(symbol, max_pages=500)),
        ("backfill", lambda: backfill(symbol, start=start, max_pages=500)),
    ]
    failed = False
    for name, step in steps:
        try:
            step()
        except Exception:
            logger.exception("Sentiment %s step failed; continuing", name)
            failed = True

    with SessionLocal() as db:
        first, last, days = db.execute(
            select(func.min(Sentiment.ts), func.max(Sentiment.ts), func.count()).where(Sentiment.symbol == symbol)
        ).one()
    logger.info("Sentiment coverage for %s: %d days, %s to %s", symbol, days, first, last)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

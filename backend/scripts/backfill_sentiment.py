"""Backfill historical sentiment into the database.

Pages backward through CryptoCompare's news archive (real historical depth,
verified back to 2013) and scores each page with the pretrained sentiment
model as it goes. This is CPU-bound (model inference per headline) plus a lot
of HTTP requests for a multi-year range — consider starting with a narrower
`--start` (e.g. the last year) and widening it in later runs rather than
pulling everything at once. Safe to re-run: already-seen days are skipped
via `ON CONFLICT DO NOTHING`.

Usage:
    python -m scripts.backfill_sentiment --symbol BTC/USD --start 2024-01-01
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

from app.core.config import settings
from app.core.logging import get_logger
from app.data.sentiment import backfill

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill sentiment from CryptoCompare's news archive")
    parser.add_argument("--symbol", default=settings.base_symbol)
    parser.add_argument("--start", required=True, help="ISO date, e.g. 2024-01-01")
    parser.add_argument("--max-pages", type=int, default=2000, help="safety cap on pages (~50 articles/page)")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    count = backfill(args.symbol, start, max_pages=args.max_pages)
    logger.info("Sentiment backfill complete: %d rows inserted", count)


if __name__ == "__main__":
    main()

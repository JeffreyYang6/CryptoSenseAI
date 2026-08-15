"""Backfill historical sentiment into the database.

Note: CryptoPanic's posts API is a rolling current feed with no historical
date-range query — this will only retrieve whatever the live feed still
exposes (realistically days-to-weeks), never a multi-year archive, regardless
of `--start`. See docs/future-directions.md.

Usage:
    python -m scripts.backfill_sentiment --symbol BTC/USD --start 2020-01-01
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

from app.core.config import settings
from app.core.logging import get_logger
from app.data.sentiment import backfill

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill sentiment (best-effort — see module docstring)")
    parser.add_argument("--symbol", default=settings.base_symbol)
    parser.add_argument("--start", required=True, help="ISO date, e.g. 2020-01-01")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    count = backfill(args.symbol, start)
    logger.info("Sentiment backfill complete: %d rows inserted", count)


if __name__ == "__main__":
    main()

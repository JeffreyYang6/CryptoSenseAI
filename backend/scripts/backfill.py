"""Backfill historical candles into the database.

Usage:
    python -m scripts.backfill --symbol BTC/USD --timeframe 1d --start 2020-01-01
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

from app.core.config import settings
from app.core.logging import get_logger
from app.data.ingestion import backfill

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill OHLCV candles")
    parser.add_argument("--symbol", default=settings.base_symbol)
    parser.add_argument("--timeframe", default=settings.timeframe)
    parser.add_argument("--start", required=True, help="ISO date, e.g. 2020-01-01")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    count = backfill(args.symbol, args.timeframe, start)
    logger.info("Backfill complete: %d candles inserted", count)


if __name__ == "__main__":
    main()

"""Train a model from stored candles and register it.

Usage:
    python -m scripts.train --symbol BTC/USD
"""
from __future__ import annotations

import argparse

from app.api.routes.candles import load_candles
from app.api.routes.sentiment import load_sentiment
from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.trainer import train

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the trading model")
    parser.add_argument("--symbol", default=settings.base_symbol)
    parser.add_argument("--threshold", type=float, default=0.01)
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--no-sentiment", action="store_true", help="train without the sentiment feature")
    args = parser.parse_args()

    with SessionLocal() as db:
        candles = load_candles(db, args.symbol)
        sentiment = None if args.no_sentiment else load_sentiment(db, args.symbol)

    if candles.empty:
        raise SystemExit(f"No candles stored for {args.symbol} — run backfill first")

    artifact = train(
        candles,
        sentiment=sentiment,
        label_threshold=args.threshold,
        test_fraction=args.test_fraction,
    )
    logger.info("Trained model %s with metrics %s", artifact.version, artifact.metrics)


if __name__ == "__main__":
    main()

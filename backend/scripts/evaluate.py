"""Walk-forward (time-series CV) evaluation of the model — evaluation only.

Reports per-fold accuracy vs. a naive baseline (the `edge`) and an economic
backtest vs. buy-and-hold. Does not train/save a production model.

Usage:
    python -m scripts.evaluate --symbol BTC/USD --splits 5
"""
from __future__ import annotations

import argparse

from app.api.routes.candles import load_candles
from app.api.routes.sentiment import load_sentiment
from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.trainer import walk_forward_validate

logger = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Walk-forward evaluate the trading model")
    parser.add_argument("--symbol", default=settings.base_symbol)
    parser.add_argument("--threshold", type=float, default=0.01, help="BUY/SELL dead-band")
    parser.add_argument("--splits", type=int, default=5, help="number of walk-forward folds")
    parser.add_argument("--fee", type=float, default=0.001, help="per-trade fee (0.001 = 0.1%%)")
    parser.add_argument("--binary", action="store_true", help="use UP/DOWN target instead of BUY/SELL/HOLD")
    parser.add_argument(
        "--prob-threshold", type=float, default=0.5,
        help="binary only: go long when P(UP) >= this (>0.5 adds a HOLD band)",
    )
    parser.add_argument("--horizon", type=int, default=1, help="predict N days ahead instead of next-day")
    parser.add_argument(
        "--no-sentiment", action="store_true",
        help="evaluate without the sentiment feature (price-only baseline, for A/B comparison)",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        candles = load_candles(db, args.symbol)
        sentiment = None if args.no_sentiment else load_sentiment(db, args.symbol)
    if candles.empty:
        raise SystemExit(f"No candles stored for {args.symbol} — run backfill first")

    result = walk_forward_validate(
        candles,
        sentiment=sentiment,
        label_threshold=args.threshold,
        n_splits=args.splits,
        fee=args.fee,
        binary=args.binary,
        prob_threshold=args.prob_threshold,
        horizon=args.horizon,
    )

    mode = f"binary UP/DOWN, P(UP)>={args.prob_threshold}" if args.binary else "3-class BUY/SELL/HOLD"
    sentiment_note = "no sentiment" if args.no_sentiment else "with sentiment"
    print(
        f"\nWalk-forward validation: {args.symbol}  "
        f"({args.splits} folds, fee={args.fee:.3%}, horizon={args.horizon}d, {mode}, {sentiment_note})"
    )
    print("-" * 92)
    print(
        f"{'fold':>4} {'n_train':>8} {'n_test':>7} {'acc':>7} {'base':>7} {'edge':>8} "
        f"{'f1':>6} {'strat%':>8} {'b&h%':>8} {'maxpred':>8}"
    )
    for f in result["folds"]:
        print(
            f"{f['fold']:>4} {f['n_train']:>8} {f['n_test']:>7} {f['accuracy']:>7.3f} "
            f"{f['baseline_acc']:>7.3f} {f['edge']:>+8.3f} {f['f1_macro']:>6.3f} "
            f"{f['strategy_return'] * 100:>8.1f} {f['buy_hold_return'] * 100:>8.1f} {f['top_pred_frac']:>8.2f}"
        )
    print("-" * 92)

    s = result["summary"]
    print(
        f"MEAN  acc={s['accuracy']['mean']:.3f}  baseline={s['baseline_acc']['mean']:.3f}  "
        f"edge={s['edge']['mean']:+.3f} (+/-{s['edge']['std']:.3f})  f1={s['f1_macro']['mean']:.3f}"
    )
    print(
        f"MEAN  strategy={s['strategy_return']['mean'] * 100:.1f}%  "
        f"buy_hold={s['buy_hold_return']['mean'] * 100:.1f}%"
    )

    # Treat a sub-0.5pp mean edge as noise, not skill.
    edge = s["edge"]["mean"]
    if edge > 0.005:
        verdict = "EDGE over baseline"
    elif edge < -0.005:
        verdict = "WORSE than baseline"
    else:
        verdict = "NO EDGE (indistinguishable from naive baseline)"
    print(f"\nVerdict: {verdict}  --  mean edge {edge:+.3f}")
    print("(maxpred near 1.0 in a fold = model collapsed to one class)")


if __name__ == "__main__":
    main()

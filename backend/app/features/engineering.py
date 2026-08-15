"""Feature engineering.

Turns a raw OHLCV DataFrame into the model's feature matrix. Keep this the
single source of truth for feature definitions so training and inference use
identical columns (avoid train/serve skew).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Columns the model consumes, in a fixed order.
FEATURE_COLUMNS: list[str] = [
    "return_1d",
    "return_7d",
    "sma_7",
    "sma_21",
    "sma_ratio",
    "volatility_7d",
    "rsi_14",
    "volume_change",
    # Longer-lookback trend/momentum ("more memory" per docs/design.md).
    "return_14d",
    "return_30d",
    "sma_50",
    "sma_ratio_50",
    "dist_from_sma50",
    "macd_hist",
    # Volatility regime.
    "volatility_14d",
    "volatility_30d",
    "atr_14",
    "bb_width_20",
    "bb_position_20",
    # Volume regime.
    "volume_sma_ratio",
    # Sentiment (plan step 6) — see build_features' `sentiment` param.
    "sentiment_score",
    "sentiment_sample_size",
    "has_news",
]


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    true_range = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    return true_range.rolling(period).mean()


def build_features(df: pd.DataFrame, sentiment: pd.DataFrame | None = None) -> pd.DataFrame:
    """Compute features from OHLCV, optionally merging in daily sentiment.

    Expects columns: open, high, low, close, volume (indexed/sorted by ts).
    `sentiment`, if given, is a ts-indexed DataFrame with columns
    [score, sample_size] (see `app/api/routes/sentiment.py::load_sentiment`).
    Returns the input frame with `FEATURE_COLUMNS` added. Rows with NaNs from
    rolling windows are dropped by the caller (or via `validation`).
    """
    out = df.sort_index().copy()

    out["return_1d"] = out["close"].pct_change(1)
    out["return_7d"] = out["close"].pct_change(7)
    out["sma_7"] = out["close"].rolling(7).mean()
    out["sma_21"] = out["close"].rolling(21).mean()
    out["sma_ratio"] = out["sma_7"] / out["sma_21"]
    out["volatility_7d"] = out["return_1d"].rolling(7).std()
    out["rsi_14"] = _rsi(out["close"], 14)
    out["volume_change"] = out["volume"].pct_change(1)

    # Longer-lookback trend/momentum.
    out["return_14d"] = out["close"].pct_change(14)
    out["return_30d"] = out["close"].pct_change(30)
    out["sma_50"] = out["close"].rolling(50).mean()
    out["sma_ratio_50"] = out["sma_21"] / out["sma_50"]
    out["dist_from_sma50"] = out["close"] / out["sma_50"] - 1
    ema_12 = out["close"].ewm(span=12, adjust=False).mean()
    ema_26 = out["close"].ewm(span=26, adjust=False).mean()
    macd = ema_12 - ema_26
    macd_signal = macd.ewm(span=9, adjust=False).mean()
    out["macd_hist"] = macd - macd_signal

    # Volatility regime.
    out["volatility_14d"] = out["return_1d"].rolling(14).std()
    out["volatility_30d"] = out["return_1d"].rolling(30).std()
    out["atr_14"] = _atr(out["high"], out["low"], out["close"], 14)
    bb_mid = out["close"].rolling(20).mean()
    bb_std = out["close"].rolling(20).std()
    bb_upper = bb_mid + 2 * bb_std
    bb_lower = bb_mid - 2 * bb_std
    out["bb_width_20"] = (bb_upper - bb_lower) / bb_mid
    out["bb_position_20"] = (out["close"] - bb_lower) / (bb_upper - bb_lower)

    # Volume regime.
    out["volume_sma_ratio"] = out["volume"] / out["volume"].rolling(21).mean()

    # Sentiment. Asof-merge (not a plain join, which would break on any
    # sub-day clock drift between candle/sentiment ts) with a tight 1-day
    # tolerance (not unbounded, which would silently carry a stale score
    # forward across multi-day news gaps and inflate apparent predictiveness
    # for the wrong reason). Rows outside the window get NaN.
    if sentiment is not None and not sentiment.empty:
        out = pd.merge_asof(
            out.reset_index(names="ts"),
            sentiment.reset_index(names="ts")[["ts", "score", "sample_size"]].sort_values("ts"),
            on="ts",
            direction="backward",
            tolerance=pd.Timedelta(days=1),
        ).set_index("ts")
    else:
        out["score"] = np.nan
        out["sample_size"] = np.nan

    # `has_news` distinguishes "confirmed neutral sentiment" from "no news
    # that day" — both would otherwise collapse to the same 0.0 fill below.
    out["has_news"] = out["sample_size"].notna().astype(int)
    out["sentiment_score"] = out["score"].fillna(0.0)
    out["sentiment_sample_size"] = out["sample_size"].fillna(0)
    out = out.drop(columns=["score", "sample_size"])

    return out

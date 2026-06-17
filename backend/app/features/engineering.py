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
]


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute features from OHLCV.

    Expects columns: open, high, low, close, volume (indexed/sorted by ts).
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

    return out

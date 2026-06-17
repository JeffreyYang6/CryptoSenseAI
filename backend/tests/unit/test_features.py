"""Unit tests for feature engineering and labeling (pure pandas, no DB)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.features.engineering import FEATURE_COLUMNS, build_features
from app.features.labels import make_labels
from app.features.validation import clean_dataset


def _synthetic_candles(n: int = 60) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.Series(np.linspace(100, 200, n), index=idx)
    return pd.DataFrame(
        {
            "open": close.shift(1).fillna(close.iloc[0]),
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": pd.Series(np.linspace(10, 20, n), index=idx),
        }
    )


def test_build_features_adds_all_columns():
    df = build_features(_synthetic_candles())
    for col in FEATURE_COLUMNS:
        assert col in df.columns


def test_clean_dataset_drops_warmup_nans():
    df = clean_dataset(build_features(_synthetic_candles()))
    assert not df[FEATURE_COLUMNS].isna().any().any()


def test_make_labels_values_are_valid():
    df = _synthetic_candles()
    labels = make_labels(df, threshold=0.0).dropna()
    assert set(labels.unique()).issubset({"BUY", "SELL", "HOLD"})
    # Steadily rising series -> last labeled row should be BUY.
    assert labels.iloc[-1] == "BUY"

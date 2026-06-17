"""Integration test: train -> register -> predict, end to end (no DB/network).

Uses a temporary saved_models dir so it doesn't touch real artifacts.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.models import registry
from app.models.predictor import Predictor
from app.models.trainer import train


def _noisy_candles(n: int = 400, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-01-01", periods=n, freq="D", tz="UTC")
    returns = rng.normal(0, 0.02, n)
    close = pd.Series(100 * np.exp(np.cumsum(returns)), index=idx)
    return pd.DataFrame(
        {
            "open": close.shift(1).fillna(close.iloc[0]),
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": pd.Series(rng.uniform(10, 100, n), index=idx),
        }
    )


def test_train_then_predict(tmp_path, monkeypatch):
    monkeypatch.setattr(registry.settings, "saved_models_dir", tmp_path)

    candles = _noisy_candles()
    artifact = train(candles, version="testmodel", make_current=True)

    assert artifact.version == "testmodel"
    assert registry.current_version() == "testmodel"

    predictor = Predictor.from_registry()
    signal = predictor.predict("BTC/USD", candles)
    assert signal.signal in {"BUY", "SELL", "HOLD"}
    assert 0.0 <= signal.probability <= 1.0

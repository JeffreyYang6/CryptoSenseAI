"""The equity curve (/backtest's `curve`) and summary metrics share one rule."""
from __future__ import annotations

import pandas as pd
import pytest

from app.models import evaluator


def _series(values):
    idx = pd.date_range("2026-01-01", periods=len(values), freq="D")
    return pd.Series(values, index=idx)


def test_hold_carries_position_and_leading_hold_is_flat():
    signals = _series(["HOLD", "BUY", "HOLD", "SELL", "HOLD"])
    returns = _series([0.10, 0.02, 0.03, -0.05, 0.04])
    sr = evaluator.strategy_returns(signals, returns)
    assert sr["position"].tolist() == [0.0, 1.0, 1.0, 0.0, 0.0]
    assert sr["strat_ret"].tolist() == pytest.approx([0.0, 0.02, 0.03, 0.0, 0.0])


def test_fees_charged_per_position_change():
    signals = _series(["BUY", "HOLD", "SELL"])
    returns = _series([0.01, 0.01, 0.01])
    sr = evaluator.strategy_returns(signals, returns, fee=0.001)
    assert sr["change"].tolist() == [1.0, 0.0, 1.0]
    assert sr["strat_ret"].tolist() == pytest.approx([0.009, 0.01, -0.001])


def test_curve_end_matches_reported_total_return():
    signals = _series(["BUY", "HOLD", "SELL", "BUY", "HOLD", "HOLD"])
    returns = _series([0.02, -0.01, 0.03, 0.01, 0.02, None])  # last next-return unknown
    metrics = evaluator.backtest(signals, returns, fee=0.0025)
    sr = evaluator.strategy_returns(signals, returns, fee=0.0025)
    curve_end = float((1 + sr["strat_ret"]).cumprod().iloc[-1])
    assert len(sr) == metrics["n_periods"] == 5
    assert curve_end - 1 == pytest.approx(metrics["total_return"])

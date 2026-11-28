"""Model evaluation and backtesting."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score

from app.core.logging import get_logger

logger = get_logger(__name__)


def classification_metrics(estimator, X: pd.DataFrame, y_true: pd.Series) -> dict[str, float]:
    """Standard classification metrics on a held-out set."""
    y_pred = estimator.predict(X)
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "f1_macro": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "n": int(len(y_true)),
    }


def strategy_returns(signals: pd.Series, returns: pd.Series, fee: float = 0.0) -> pd.DataFrame:
    """Per-period position and net strategy return for the long/flat rule.

    - `signals`: BUY/SELL/HOLD aligned to each period.
    - `returns`: that period's realized return (e.g. next-day return).
    - Strategy (see docs/design.md): BUY enters (long), SELL exits (flat), and
      HOLD keeps the current position. We start flat until the first BUY/SELL.
      `fee` is subtracted on each position change.

    Returns columns: ret (asset return), position (0/1), change (0/1),
    strat_ret (net of fees). Rows with a missing signal or return are dropped.
    """
    aligned = pd.DataFrame({"signal": signals, "ret": returns}).dropna()
    # Map decisions to a target position; HOLD -> NaN so it carries forward.
    # ffill propagates the last BUY/SELL through HOLD periods; leading HOLDs
    # (before any signal) fill to 0 = flat.
    position = aligned["signal"].map({"BUY": 1.0, "SELL": 0.0}).ffill().fillna(0.0)
    changes = position.diff().abs().fillna(position.abs())
    return pd.DataFrame(
        {
            "ret": aligned["ret"],
            "position": position,
            "change": changes,
            "strat_ret": position * aligned["ret"] - changes * fee,
        }
    )


def backtest(signals: pd.Series, returns: pd.Series, fee: float = 0.0) -> dict[str, float]:
    """Naive long/flat backtest — see `strategy_returns` for the rule.

    Returns summary stats (total/annualized return, Sharpe, max drawdown).
    """
    sr = strategy_returns(signals, returns, fee=fee)
    strat_ret = sr["strat_ret"]

    equity = (1 + strat_ret).cumprod()
    total_return = float(equity.iloc[-1] - 1) if len(equity) else 0.0

    daily_std = float(strat_ret.std())
    sharpe = float(np.sqrt(365) * strat_ret.mean() / daily_std) if daily_std else 0.0

    running_max = equity.cummax()
    drawdown = (equity / running_max - 1.0) if len(equity) else pd.Series(dtype=float)
    max_drawdown = float(drawdown.min()) if len(drawdown) else 0.0

    metrics = {
        "total_return": total_return,
        "sharpe": sharpe,
        "max_drawdown": max_drawdown,
        "n_periods": int(len(sr)),
        "n_trades": int(sr["change"].sum()),
    }
    logger.info("Backtest: %s", metrics)
    return metrics

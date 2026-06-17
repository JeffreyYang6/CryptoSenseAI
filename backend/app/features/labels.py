"""Target labels for supervised training.

Default target: the sign of next-day return, bucketed into BUY / SELL / HOLD
using a dead-band so tiny moves don't generate noisy signals.
"""
from __future__ import annotations

import pandas as pd

LABELS = ("SELL", "HOLD", "BUY")


def make_labels(df: pd.DataFrame, threshold: float = 0.01) -> pd.Series:
    """Label each row by the *next* day's return.

    - return >  threshold  -> BUY
    - return < -threshold  -> SELL
    - otherwise            -> HOLD

    The last row gets NaN (no future return known) and should be dropped before
    training.
    """
    next_return = df["close"].shift(-1) / df["close"] - 1.0

    label = pd.Series("HOLD", index=df.index, dtype="object")
    label[next_return > threshold] = "BUY"
    label[next_return < -threshold] = "SELL"
    label[next_return.isna()] = pd.NA
    return label

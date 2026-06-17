"""Dataset validation / cleaning before training or inference."""
from __future__ import annotations

import pandas as pd

from app.core.logging import get_logger
from app.features.engineering import FEATURE_COLUMNS

logger = get_logger(__name__)


def clean_dataset(df: pd.DataFrame, feature_cols: list[str] | None = None) -> pd.DataFrame:
    """Drop rows with NaN/inf in the feature columns.

    NaNs come from rolling-window warmup and pct_change on the first row.
    """
    feature_cols = feature_cols or FEATURE_COLUMNS
    before = len(df)
    cleaned = df.replace([float("inf"), float("-inf")], pd.NA).dropna(subset=feature_cols)
    dropped = before - len(cleaned)
    if dropped:
        logger.info("Dropped %d/%d rows with missing/inf features", dropped, before)
    return cleaned


def assert_chronological(df: pd.DataFrame) -> None:
    """Guard against look-ahead leakage: index must be sorted ascending."""
    if not df.index.is_monotonic_increasing:
        raise ValueError("Dataset index is not sorted ascending by time")

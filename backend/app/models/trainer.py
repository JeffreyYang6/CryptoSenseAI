"""Model training.

Trains a classifier on engineered features to predict BUY / SELL / HOLD, then
saves the artifact to the registry. Uses a time-ordered split (no shuffling) to
avoid look-ahead leakage.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, StandardScaler
from xgboost import XGBClassifier

from app.core.logging import get_logger
from app.features.engineering import FEATURE_COLUMNS, build_features
from app.features.labels import LABELS, make_binary_labels, make_labels
from app.features.validation import assert_chronological, clean_dataset
from app.models import evaluator, registry
from app.models.registry import ModelArtifact

logger = get_logger(__name__)


class _StringLabelXGBClassifier(BaseEstimator, ClassifierMixin):
    """XGBClassifier only accepts y pre-encoded as 0..n_classes-1; this restores
    sklearn's usual behavior of accepting/returning the original string labels
    (BUY/SELL/HOLD, UP/DOWN) so callers don't need to know about the encoding.
    """

    def __init__(self, random_state: int | None = None):
        self.random_state = random_state

    def fit(self, X, y):
        self._encoder = LabelEncoder()
        y_encoded = self._encoder.fit_transform(y)
        self._model = XGBClassifier(random_state=self.random_state)
        self._model.fit(X, y_encoded)
        self.classes_ = self._encoder.classes_
        return self

    def predict(self, X):
        return self._encoder.inverse_transform(self._model.predict(X))

    def predict_proba(self, X):
        return self._model.predict_proba(X)


def _build_pipeline() -> Pipeline:
    return Pipeline(
        steps=[
            ("scaler", StandardScaler()),
            ("clf", _StringLabelXGBClassifier(random_state=42)),
        ]
    )


def train(
    candles: pd.DataFrame,
    *,
    sentiment: pd.DataFrame | None = None,
    label_threshold: float = 0.01,
    test_fraction: float = 0.2,
    version: str | None = None,
    make_current: bool = True,
) -> ModelArtifact:
    """Train on a candles DataFrame (indexed by ts) and persist the result.

    `sentiment`, if given, is passed straight through to `build_features` —
    see its docstring for the expected shape.

    Returns the saved `ModelArtifact`.
    """
    assert_chronological(candles)

    featured = build_features(candles, sentiment)
    featured["label"] = make_labels(featured, threshold=label_threshold)
    featured = clean_dataset(featured).dropna(subset=["label"])

    if featured.empty:
        raise ValueError("No rows left after feature engineering / labeling")

    X = featured[FEATURE_COLUMNS]
    y = featured["label"]

    split = int(len(featured) * (1 - test_fraction))
    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    pipeline = _build_pipeline()
    pipeline.fit(X_train, y_train)

    metrics = evaluator.classification_metrics(pipeline, X_test, y_test) if len(X_test) else {}
    logger.info("Trained model; test metrics: %s", metrics)

    version = version or datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    artifact = ModelArtifact(
        version=version,
        estimator=pipeline,
        feature_columns=FEATURE_COLUMNS,
        labels=list(LABELS),
        metrics=metrics,
        metadata={
            "n_train": len(X_train),
            "n_test": len(X_test),
            "label_threshold": label_threshold,
            # Training cutoff as dates, so backtests can separate in-sample
            # (the model has seen these rows) from genuinely out-of-sample.
            "train_end": X_train.index[-1].isoformat() if len(X_train) else None,
            "test_start": X_test.index[0].isoformat() if len(X_test) else None,
        },
    )
    registry.save(artifact, make_current=make_current)
    return artifact


def walk_forward_validate(
    candles: pd.DataFrame,
    *,
    sentiment: pd.DataFrame | None = None,
    label_threshold: float = 0.01,
    n_splits: int = 5,
    fee: float = 0.001,
    binary: bool = False,
    prob_threshold: float = 0.5,
    horizon: int = 1,
) -> dict:
    """Time-series cross-validation (walk-forward) — a trustworthy skill estimate.

    Uses expanding-window folds (`TimeSeriesSplit`): train on the past, test on
    the next unseen chunk, roll forward. For each fold we report classification
    accuracy vs. a naive "always predict the train-majority class" baseline
    (the `edge`), plus an economic backtest vs. buy-and-hold. Models are trained
    fresh per fold and never see future data.

    - `binary=False`: 3-class BUY/SELL/HOLD target (dead-band = `label_threshold`).
    - `binary=True`: UP/DOWN target; trades are derived from P(UP) via
      `prob_threshold` — long when P(UP) >= prob_threshold, exit when
      P(UP) <= 1 - prob_threshold, else HOLD (keep position). A threshold of 0.5
      means no HOLD band; > 0.5 stays flat unless confident.
    - `horizon`: predict `horizon` days ahead instead of next-day (default 1).
      horizon > 1 makes adjacent rows' labels overlap (autocorrelated targets)
      — expected for a coarser-horizon test, not a bug. The backtest's
      per-row return is also `horizon`-day-ahead to match, so `strategy_return`
      here is NOT a realistic "trade every day" backtest at horizon > 1 (it's
      overlapping, non-compounding windows) — use it only to compare
      classification edge across horizons, not as a return estimate.
    - `sentiment`: passed straight through to `build_features`; pass `None`
      (or omit) for a price-only baseline run to compare against.

    Does NOT save any model — this is evaluation only.
    """
    assert_chronological(candles)

    featured = build_features(candles, sentiment)
    featured["label"] = (
        make_binary_labels(featured, horizon=horizon)
        if binary
        else make_labels(featured, threshold=label_threshold, horizon=horizon)
    )
    featured = clean_dataset(featured).dropna(subset=["label"])
    if featured.empty:
        raise ValueError("No rows left after feature engineering / labeling")

    X = featured[FEATURE_COLUMNS]
    y = featured["label"]
    next_return = featured["close"].shift(-horizon) / featured["close"] - 1.0

    folds: list[dict] = []
    for i, (train_idx, test_idx) in enumerate(TimeSeriesSplit(n_splits=n_splits).split(X), start=1):
        X_tr, X_te = X.iloc[train_idx], X.iloc[test_idx]
        y_tr, y_te = y.iloc[train_idx], y.iloc[test_idx]

        pipeline = _build_pipeline()
        pipeline.fit(X_tr, y_tr)

        cls_metrics = evaluator.classification_metrics(pipeline, X_te, y_te)
        majority = y_tr.value_counts().idxmax()
        baseline_acc = float((y_te == majority).mean())

        # `raw_pred` = the model's class prediction (for collapse detection);
        # `signals` = BUY/SELL/HOLD decisions fed to the backtest.
        raw_pred = pd.Series(pipeline.predict(X_te), index=X_te.index)
        if binary:
            p_up = pipeline.predict_proba(X_te)[:, list(pipeline.classes_).index("UP")]
            signals = pd.Series(
                np.where(
                    p_up >= prob_threshold,
                    "BUY",
                    np.where(p_up <= 1.0 - prob_threshold, "SELL", "HOLD"),
                ),
                index=X_te.index,
            )
        else:
            signals = raw_pred

        bt = evaluator.backtest(signals, next_return.iloc[test_idx], fee=fee)
        te_close = featured["close"].iloc[test_idx]
        buy_hold = float(te_close.iloc[-1] / te_close.iloc[0] - 1.0) if len(te_close) > 1 else 0.0
        top_pred_frac = float(raw_pred.value_counts(normalize=True).max())

        folds.append(
            {
                "fold": i,
                "n_train": len(train_idx),
                "n_test": len(test_idx),
                "accuracy": cls_metrics["accuracy"],
                "baseline_acc": baseline_acc,
                "edge": cls_metrics["accuracy"] - baseline_acc,
                "f1_macro": cls_metrics["f1_macro"],
                "strategy_return": bt["total_return"],
                "buy_hold_return": buy_hold,
                "sharpe": bt["sharpe"],
                "n_trades": bt["n_trades"],
                "top_pred_frac": top_pred_frac,
            }
        )

    def _agg(key: str) -> dict[str, float]:
        vals = [f[key] for f in folds]
        return {"mean": statistics.fmean(vals), "std": statistics.pstdev(vals)}

    summary = {
        k: _agg(k)
        for k in ("accuracy", "baseline_acc", "edge", "f1_macro", "strategy_return", "buy_hold_return", "sharpe")
    }
    logger.info("Walk-forward summary: %s", summary)
    return {"folds": folds, "summary": summary}

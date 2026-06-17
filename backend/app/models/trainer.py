"""Model training.

Trains a classifier on engineered features to predict BUY / SELL / HOLD, then
saves the artifact to the registry. Uses a time-ordered split (no shuffling) to
avoid look-ahead leakage.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.core.logging import get_logger
from app.features.engineering import FEATURE_COLUMNS, build_features
from app.features.labels import LABELS, make_labels
from app.features.validation import assert_chronological, clean_dataset
from app.models import evaluator, registry
from app.models.registry import ModelArtifact

logger = get_logger(__name__)


def _build_pipeline() -> Pipeline:
    return Pipeline(
        steps=[
            ("scaler", StandardScaler()),
            ("clf", GradientBoostingClassifier(random_state=42)),
        ]
    )


def train(
    candles: pd.DataFrame,
    *,
    label_threshold: float = 0.01,
    test_fraction: float = 0.2,
    version: str | None = None,
    make_current: bool = True,
) -> ModelArtifact:
    """Train on a candles DataFrame (indexed by ts) and persist the result.

    Returns the saved `ModelArtifact`.
    """
    assert_chronological(candles)

    featured = build_features(candles)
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
        metadata={"n_train": len(X_train), "n_test": len(X_test), "label_threshold": label_threshold},
    )
    registry.save(artifact, make_current=make_current)
    return artifact

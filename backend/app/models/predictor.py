"""Inference: turn the latest candles into a trading signal."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.core.logging import get_logger
from app.features.engineering import build_features
from app.features.validation import clean_dataset
from app.models import registry
from app.models.registry import ModelArtifact

logger = get_logger(__name__)


@dataclass
class Signal:
    symbol: str
    signal: str  # BUY / SELL / HOLD
    probability: float
    model_version: str


class Predictor:
    """Wraps a loaded model artifact for repeated inference."""

    def __init__(self, artifact: ModelArtifact):
        self.artifact = artifact

    @classmethod
    def from_registry(cls, version: str | None = None) -> "Predictor":
        artifact = registry.load(version)
        if artifact is None:
            raise RuntimeError("No trained model available — run training first")
        return cls(artifact)

    def predict(self, symbol: str, candles: pd.DataFrame, sentiment: pd.DataFrame | None = None) -> Signal:
        """Predict a signal from a candles DataFrame (indexed by ts).

        `sentiment`, if given, is passed straight through to `build_features`.
        """
        featured = clean_dataset(build_features(candles, sentiment), self.artifact.feature_columns)
        if featured.empty:
            raise ValueError("Not enough candles to compute features for prediction")

        latest = featured[self.artifact.feature_columns].iloc[[-1]]
        estimator = self.artifact.estimator

        label = str(estimator.predict(latest)[0])
        proba = 0.0
        if hasattr(estimator, "predict_proba"):
            classes = list(estimator.classes_)
            proba = float(estimator.predict_proba(latest)[0][classes.index(label)])

        logger.info("Prediction for %s: %s (p=%.3f)", symbol, label, proba)
        return Signal(symbol=symbol, signal=label, probability=proba, model_version=self.artifact.version)

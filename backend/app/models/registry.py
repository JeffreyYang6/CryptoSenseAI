"""Model artifact registry.

Persists trained models to `saved_models/` and tracks which one is "current".
A model artifact bundles the estimator plus the feature list and metadata so
inference can validate compatibility.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import joblib

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_CURRENT_POINTER = "current.txt"


@dataclass
class ModelArtifact:
    """An estimator plus everything needed to reproduce its inputs."""

    version: str
    estimator: Any
    feature_columns: list[str]
    labels: list[str]
    metrics: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


def _models_dir() -> Path:
    settings.saved_models_dir.mkdir(parents=True, exist_ok=True)
    return settings.saved_models_dir


def save(artifact: ModelArtifact, make_current: bool = True) -> Path:
    """Persist an artifact under `saved_models/<version>/`."""
    dest = _models_dir() / artifact.version
    dest.mkdir(parents=True, exist_ok=True)

    joblib.dump(artifact.estimator, dest / "model.joblib")
    meta = {
        "version": artifact.version,
        "feature_columns": artifact.feature_columns,
        "labels": artifact.labels,
        "metrics": artifact.metrics,
        "metadata": artifact.metadata,
    }
    (dest / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    if make_current:
        set_current(artifact.version)
    logger.info("Saved model %s (current=%s)", artifact.version, make_current)
    return dest


def set_current(version: str) -> None:
    (_models_dir() / _CURRENT_POINTER).write_text(version, encoding="utf-8")


def current_version() -> str | None:
    pointer = _models_dir() / _CURRENT_POINTER
    return pointer.read_text(encoding="utf-8").strip() if pointer.exists() else None


def load(version: str | None = None) -> ModelArtifact | None:
    """Load an artifact by version, or the current one if `version` is None."""
    version = version or current_version()
    if not version:
        logger.warning("No model version available to load")
        return None

    src = _models_dir() / version
    if not (src / "model.joblib").exists():
        logger.warning("Model artifact missing: %s", src)
        return None

    estimator = joblib.load(src / "model.joblib")
    meta = json.loads((src / "meta.json").read_text(encoding="utf-8"))
    return ModelArtifact(
        version=meta["version"],
        estimator=estimator,
        feature_columns=meta["feature_columns"],
        labels=meta["labels"],
        metrics=meta.get("metrics", {}),
        metadata=meta.get("metadata", {}),
    )


def list_versions() -> list[str]:
    base = _models_dir()
    return sorted(p.name for p in base.iterdir() if p.is_dir())

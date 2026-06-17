"""Model status endpoint: which model is live and its training metrics."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.models import registry

router = APIRouter(prefix="/model", tags=["Model"])


class ModelStatusResponse(BaseModel):
    current_version: str | None
    available_versions: list[str]
    feature_columns: list[str]
    metrics: dict


@router.get("/status", response_model=ModelStatusResponse)
def model_status() -> ModelStatusResponse:
    artifact = registry.load()
    return ModelStatusResponse(
        current_version=registry.current_version(),
        available_versions=registry.list_versions(),
        feature_columns=artifact.feature_columns if artifact else [],
        metrics=artifact.metrics if artifact else {},
    )

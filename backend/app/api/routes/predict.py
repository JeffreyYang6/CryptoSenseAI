"""Prediction endpoint: latest BUY/SELL/HOLD signal for a symbol."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.routes.candles import load_candles
from app.core.config import settings
from app.db.session import get_db
from app.models.predictor import Predictor

router = APIRouter(prefix="/predict", tags=["Predict"])


class PredictionResponse(BaseModel):
    symbol: str
    signal: str
    probability: float
    model_version: str


@router.get("", response_model=PredictionResponse)
def predict(
    symbol: str = Query(default=None),
    model_version: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> PredictionResponse:
    symbol = symbol or settings.base_symbol

    df = load_candles(db, symbol, limit=200)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No candles stored for {symbol}")

    try:
        predictor = Predictor.from_registry(model_version)
        signal = predictor.predict(symbol, df)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return PredictionResponse(
        symbol=signal.symbol,
        signal=signal.signal,
        probability=signal.probability,
        model_version=signal.model_version,
    )

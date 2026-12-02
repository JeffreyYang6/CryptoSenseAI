"""Prediction endpoint: latest BUY/SELL/HOLD signal for a symbol."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.routes.candles import load_candles
from app.api.routes.sentiment import load_sentiment
from app.core.config import settings
from app.db.session import get_db
from app.models.predictor import Predictor
from app.trading.executor import _utcnow, closed_candles

router = APIRouter(prefix="/predict", tags=["Predict"])


class PredictionResponse(BaseModel):
    symbol: str
    signal: str
    probability: float
    model_version: str
    as_of: datetime  # latest stored candle the signal was computed from


@router.get("", response_model=PredictionResponse)
def predict(
    symbol: str = Query(default=None),
    model_version: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> PredictionResponse:
    symbol = symbol or settings.base_symbol

    # Closed candles only, same as the trading bot: today's still-forming
    # candle would give a signal that keeps changing until 00:00 UTC.
    df = closed_candles(load_candles(db, symbol, limit=200), _utcnow())
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No candles stored for {symbol}")
    # Latest *stored* sentiment, not a live fetch — a live HTTP + model-scoring
    # call on every prediction request would add real latency and a new
    # failure mode. The scheduler tick keeps recent rows fresh instead.
    sentiment = load_sentiment(db, symbol, limit=200)

    try:
        predictor = Predictor.from_registry(model_version)
        signal = predictor.predict(symbol, df, sentiment=sentiment)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return PredictionResponse(
        symbol=signal.symbol,
        signal=signal.signal,
        probability=signal.probability,
        model_version=signal.model_version,
        as_of=df.index[-1],
    )

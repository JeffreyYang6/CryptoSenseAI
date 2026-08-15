"""Backtest endpoint: evaluate the current model over stored history."""
from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.routes.candles import load_candles
from app.api.routes.sentiment import load_sentiment
from app.core.config import settings
from app.db.session import get_db
from app.features.engineering import build_features
from app.features.validation import clean_dataset
from app.models import evaluator
from app.models.predictor import Predictor

router = APIRouter(prefix="/backtest", tags=["Backtest"])


class BacktestResponse(BaseModel):
    symbol: str
    model_version: str
    metrics: dict


@router.get("", response_model=BacktestResponse)
def run_backtest(
    symbol: str = Query(default=None),
    model_version: str | None = Query(default=None),
    fee: float = Query(default=0.0, ge=0.0, le=0.05),
    db: Session = Depends(get_db),
) -> BacktestResponse:
    symbol = symbol or settings.base_symbol

    df = load_candles(db, symbol)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No candles stored for {symbol}")
    # Full stored history, matching what training saw — leaving this out would
    # silently neutral-fill sentiment for every row with no error, a quiet
    # train/serve skew rather than a loud one.
    sentiment = load_sentiment(db, symbol)

    try:
        predictor = Predictor.from_registry(model_version)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    featured = clean_dataset(build_features(df, sentiment), predictor.artifact.feature_columns)
    if featured.empty:
        raise HTTPException(status_code=422, detail="Not enough data to backtest")

    raw = predictor.artifact.estimator.predict(featured[predictor.artifact.feature_columns])
    signals = pd.Series(raw, index=featured.index)
    next_return = featured["close"].shift(-1) / featured["close"] - 1.0

    metrics = evaluator.backtest(signals, next_return, fee=fee)
    return BacktestResponse(symbol=symbol, model_version=predictor.artifact.version, metrics=metrics)

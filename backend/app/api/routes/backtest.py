"""Backtest endpoint: evaluate the current model over stored history.

Returns the equity curve alongside summary metrics, plus where the model's
training data ends. Rows before `oos_start` were in the training set, so the
strategy's performance there is in-sample and flatters the model — callers
should present only the part from `oos_start` on as real evidence.
"""
from __future__ import annotations

from datetime import datetime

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


class EquityPoint(BaseModel):
    ts: datetime
    position: float  # 0 = flat, 1 = long, held over the following period
    strategy: float  # strategy equity, starting at 1.0 (net of fees)
    buy_hold: float  # buy-and-hold equity, starting at 1.0


class BacktestResponse(BaseModel):
    symbol: str
    model_version: str
    fee: float
    metrics: dict
    oos_start: datetime | None
    # True when the model predates `test_start` being recorded in its
    # metadata and the cutoff was reconstructed from its `n_train` row count.
    oos_start_estimated: bool
    curve: list[EquityPoint]


def _oos_start(metadata: dict, index: pd.DatetimeIndex) -> tuple[datetime | None, bool]:
    if metadata.get("test_start"):
        return pd.Timestamp(metadata["test_start"]).tz_localize(None).to_pydatetime(), False
    n_train = metadata.get("n_train")
    if isinstance(n_train, int) and 0 < n_train < len(index):
        return pd.Timestamp(index[n_train]).to_pydatetime(), True
    return None, False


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
    sr = evaluator.strategy_returns(signals, next_return, fee=fee)
    strategy = (1 + sr["strat_ret"]).cumprod()
    buy_hold = (1 + sr["ret"]).cumprod()
    curve = [
        EquityPoint(ts=ts, position=float(pos), strategy=float(s), buy_hold=float(b))
        for ts, pos, s, b in zip(sr.index, sr["position"], strategy, buy_hold)
    ]

    oos_start, estimated = _oos_start(predictor.artifact.metadata, featured.index)
    return BacktestResponse(
        symbol=symbol,
        model_version=predictor.artifact.version,
        fee=fee,
        metrics=metrics,
        oos_start=oos_start,
        oos_start_estimated=estimated,
        curve=curve,
    )

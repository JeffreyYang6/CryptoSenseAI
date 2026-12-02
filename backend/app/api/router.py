"""Top-level API router aggregating all route modules."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import backtest, candles, model_status, predict, sentiment, trading

router = APIRouter()
router.include_router(predict.router)
router.include_router(backtest.router)
router.include_router(candles.router)
router.include_router(model_status.router)
router.include_router(sentiment.router)
router.include_router(trading.router)

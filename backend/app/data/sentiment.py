"""Sentiment analysis (placeholder).

Step 6 of the plan: pull news/social text for a symbol and produce a sentiment
score to feed into the trading signal. Stubbed until earlier steps land.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class SentimentScore:
    symbol: str
    score: float  # -1.0 (very bearish) .. +1.0 (very bullish)
    sample_size: int


def fetch_sentiment(symbol: str) -> SentimentScore:
    """Return an aggregate sentiment score for `symbol`.

    TODO: source text (news API / social), run an NLP/LLM scorer, aggregate.
    Returns a neutral placeholder for now.
    """
    logger.debug("Sentiment not implemented; returning neutral for %s", symbol)
    return SentimentScore(symbol=symbol, score=0.0, sample_size=0)

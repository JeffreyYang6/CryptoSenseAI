"""Sentiment analysis (plan step 6).

Fetches recent BTC news from CryptoPanic, scores each headline with a
pretrained crypto-sentiment model, aggregates to one score/day, and upserts
into the `sentiment` table. Mirrors `app/data/ingestion.py`'s shape (same
urllib-based HTTP, same on_conflict_do_nothing upsert idiom).

Known limitation: CryptoPanic's posts API is a rolling *current* feed with no
historical date-range query param. `backfill(start=...)` can only retrieve
whatever the live feed still exposes (realistically days-to-weeks), never a
multi-year archive — see docs/future-directions.md. Every day of delay
starting `ingest_latest()` on the scheduler is unrecoverable, so live
collection should start as soon as this ships even though a proper
walk-forward backtest has to wait for history to accrue.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import Sentiment
from app.db.session import SessionLocal

logger = get_logger(__name__)

_CP_BASE = "https://cryptopanic.com/api/v1/posts/"

_pipeline = None  # lazy-built HF text-classification pipeline (see _get_pipeline)


@dataclass
class SentimentScore:
    symbol: str
    score: float  # -1.0 (very bearish) .. +1.0 (very bullish)
    sample_size: int


def _parse_symbol(symbol: str) -> tuple[str, str]:
    """Split e.g. 'BTC/USD' into ('BTC', 'USD'). Defaults quote to USD."""
    base, _, quote = symbol.partition("/")
    return base.upper(), (quote or "USD").upper()


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "CryptoSenseAI/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (trusted host)
        return json.loads(resp.read().decode("utf-8"))


def _fetch_posts(symbol: str, max_pages: int = 10) -> list[dict]:
    """Fetch the current CryptoPanic feed for `symbol`'s base currency.

    No historical date-range query exists on this API — this always returns
    whatever the live/recent feed currently exposes, paginated via the
    response's `next` cursor and capped at `max_pages` to bound each call.
    """
    base, _ = _parse_symbol(symbol)
    params = {"auth_token": settings.cryptopanic_api_key, "currencies": base, "public": "true"}
    url = f"{_CP_BASE}?{urllib.parse.urlencode(params)}"

    posts: list[dict] = []
    page = 0
    while url and page < max_pages:
        payload = _http_get_json(url)
        posts.extend(payload.get("results", []))
        url = payload.get("next")
        page += 1
    return posts


def _get_pipeline():
    """Lazily build the scoring pipeline.

    `transformers`/`torch` are a multi-second import plus a one-time model
    weight download — kept off app startup and off any code path that never
    scores text, by only importing on first real use.
    """
    global _pipeline
    if _pipeline is None:
        from transformers import pipeline as hf_pipeline

        _pipeline = hf_pipeline("text-classification", model=settings.sentiment_model_name, top_k=None)
    return _pipeline


def _score_posts(posts: list[dict]) -> pd.DataFrame:
    """Score each post's title. Returns one row per post: columns [ts, score].

    `score` = P(bullish) - P(bearish), keeping more information than just the
    argmax label (a genuinely mixed/neutral post nets close to 0 either way).
    """
    if not posts:
        return pd.DataFrame(columns=["ts", "score"])

    titles = [p.get("title", "") for p in posts]
    classifier = _get_pipeline()
    results = classifier(titles, truncation=True)

    scores = []
    for label_probs in results:
        by_label = {r["label"].lower(): r["score"] for r in label_probs}
        bullish = by_label.get("bullish", by_label.get("positive", 0.0))
        bearish = by_label.get("bearish", by_label.get("negative", 0.0))
        scores.append(bullish - bearish)

    ts = [_parse_dt(p["published_at"]) for p in posts]
    return pd.DataFrame({"ts": ts, "score": scores})


def _aggregate_daily(scored: pd.DataFrame) -> pd.DataFrame:
    """Group per-post scores into one row/day: columns [ts, score, sample_size]."""
    if scored.empty:
        return pd.DataFrame(columns=["ts", "score", "sample_size"])

    day = pd.to_datetime(scored["ts"], utc=True).dt.floor("D").dt.tz_localize(None)
    grouped = scored.groupby(day)["score"].agg(["mean", "count"]).reset_index()
    grouped.columns = ["ts", "score", "sample_size"]
    return grouped


def upsert_sentiment(symbol: str, df: pd.DataFrame) -> int:
    """Insert daily sentiment rows, ignoring days that already exist."""
    if df.empty:
        return 0

    rows = [
        {
            "symbol": symbol,
            "ts": row.ts.to_pydatetime() if hasattr(row.ts, "to_pydatetime") else row.ts,
            "score": float(row.score),
            "sample_size": int(row.sample_size),
        }
        for row in df.itertuples(index=False)
    ]

    stmt = pg_insert(Sentiment).values(rows)
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol", "ts"])

    with SessionLocal() as db:
        result = db.execute(stmt)
        db.commit()
    inserted = result.rowcount or 0
    logger.info("Upserted %d/%d sentiment rows for %s", inserted, len(rows), symbol)
    return inserted


def ingest_latest(symbol: str | None = None) -> int:
    """Fetch, score, and store today's sentiment for `symbol` (scheduler tick)."""
    symbol = symbol or settings.base_symbol
    logger.info("Ingesting latest sentiment for %s", symbol)
    posts = _fetch_posts(symbol)
    daily = _aggregate_daily(_score_posts(posts))
    return upsert_sentiment(symbol, daily)


def backfill(symbol: str, start: datetime) -> int:
    """Backfill sentiment from `start` to now.

    CryptoPanic's posts API is a rolling current feed with no historical
    date-range query — this can only retrieve whatever the live feed still
    exposes, realistically days-to-weeks, never years. Logs a warning when the
    earliest post actually retrieved postdates `start` (the common case) —
    a known API limitation, not a bug.
    """
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    logger.info("Backfilling sentiment for %s from %s", symbol, start.isoformat())

    posts = _fetch_posts(symbol)
    if posts:
        earliest = min(_parse_dt(p["published_at"]) for p in posts)
        if earliest > start:
            logger.warning(
                "CryptoPanic's feed only reaches back to %s; requested start %s "
                "is older than what the live feed can retrieve (no historical "
                "archive endpoint exists) — backfilling from %s instead.",
                earliest.isoformat(), start.isoformat(), earliest.isoformat(),
            )
    posts = [p for p in posts if _parse_dt(p["published_at"]) >= start]

    daily = _aggregate_daily(_score_posts(posts))
    return upsert_sentiment(symbol, daily)


def fetch_sentiment(symbol: str) -> SentimentScore:
    """Return the most recently stored aggregate sentiment score for `symbol`.

    Thin convenience wrapper over the DB for ad-hoc/dashboard use. The
    training/inference path uses `load_sentiment` (a DataFrame loader, see
    `app/api/routes/sentiment.py`), not this.
    """
    with SessionLocal() as db:
        row = (
            db.execute(
                select(Sentiment).where(Sentiment.symbol == symbol).order_by(Sentiment.ts.desc()).limit(1)
            )
            .scalars()
            .first()
        )
    if row is None:
        logger.debug("No stored sentiment for %s; returning neutral", symbol)
        return SentimentScore(symbol=symbol, score=0.0, sample_size=0)
    return SentimentScore(symbol=symbol, score=row.score, sample_size=row.sample_size)

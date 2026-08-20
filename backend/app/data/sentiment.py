"""Sentiment analysis (plan step 6).

Fetches BTC news from CryptoCompare's News API (same provider/key already
used for OHLCV in `app/data/ingestion.py` — no separate signup), scores each
headline with a pretrained crypto-sentiment model, aggregates to one
score/day, and upserts into the `sentiment` table. Mirrors `ingestion.py`'s
shape (same urllib-based HTTP, same on_conflict_do_nothing upsert idiom).

Originally built against CryptoPanic, whose posts API turned out to be a
rolling current-feed only (no historical query, paid tiers included) — see
the 2026-08-20 update in docs/future-directions.md. Switched to CryptoCompare
News, which has a real historical archive: verified live via its `lTs`
("less than timestamp") backward-pagination param reaching real 2013-era
articles, comfortably covering the full candle history. A full-history
backfill is still a lot of requests plus CPU-bound scoring — see `backfill`'s
docstring.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import Sentiment
from app.db.session import SessionLocal

logger = get_logger(__name__)

_CC_NEWS_URL = "https://min-api.cryptocompare.com/data/v2/news/"

_pipeline = None  # lazy-built HF text-classification pipeline (see _get_pipeline)
_rate_limit_warned = False  # log the quota warning once per process, not once per page


class RateLimitError(RuntimeError):
    """CryptoCompare's news endpoint reported we're over its call quota."""


@dataclass
class SentimentScore:
    symbol: str
    score: float  # -1.0 (very bearish) .. +1.0 (very bullish)
    sample_size: int


def _parse_symbol(symbol: str) -> tuple[str, str]:
    """Split e.g. 'BTC/USD' into ('BTC', 'USD'). Defaults quote to USD."""
    base, _, quote = symbol.partition("/")
    return base.upper(), (quote or "USD").upper()


def _article_dt(article: dict) -> datetime:
    return datetime.fromtimestamp(article["published_on"], tz=timezone.utc)


def _http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "CryptoSenseAI/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (trusted host)
        return json.loads(resp.read().decode("utf-8"))


def _fetch_articles(symbol: str, lts: int | None = None) -> list[dict]:
    """Fetch one page (~50 articles) of CryptoCompare news for `symbol`.

    `lts` ("less than timestamp", CryptoCompare's own param name) pages
    backward in time: omit for the most recent page, or pass the oldest
    `published_on` seen so far minus 1 to get the next-older page.
    """
    base, _ = _parse_symbol(symbol)
    params = {"categories": base, "lang": "EN", "api_key": settings.cryptocompare_api_key}
    if lts is not None:
        params["lTs"] = lts
    url = f"{_CC_NEWS_URL}?{urllib.parse.urlencode(params)}"

    payload = _http_get_json(url)

    # `Response: "Error"` (seen for a real rate-limit block: Type 99, "You are
    # over your rate limit please upgrade your account!", Data: {}) must be
    # distinguished from "genuinely reached the end of the archive" (an empty
    # *list*, no error) — conflating them made `backfill` silently stop early
    # thinking it was done, when it had actually just been rate-limited.
    if payload.get("Response") == "Error":
        raise RateLimitError(payload.get("Message", "CryptoCompare news error"))
    if "Data" not in payload:
        # `Type` alone isn't a reliable success check — CryptoCompare uses
        # more than one success code (100, 101, ...).
        raise RuntimeError(f"CryptoCompare news error: unexpected response shape: {payload}")

    global _rate_limit_warned
    if payload.get("HasWarning") and not _rate_limit_warned:
        _rate_limit_warned = True
        logger.warning(
            "CryptoCompare's quoted call quota is exceeded (%s) — requests are still "
            "succeeding so far, so this is informational, not fatal yet.",
            payload.get("RateLimit"),
        )
    data = payload.get("Data", [])
    return data if isinstance(data, list) else []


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


def _score_articles(articles: list[dict]) -> pd.DataFrame:
    """Score each article's title. Returns one row/article: columns [ts, score].

    `score` = P(bullish) - P(bearish), keeping more information than just the
    argmax label (a genuinely mixed/neutral article nets close to 0 either way).
    """
    if not articles:
        return pd.DataFrame(columns=["ts", "score"])

    titles = [a.get("title", "") for a in articles]
    classifier = _get_pipeline()
    results = classifier(titles, truncation=True)

    scores = []
    for label_probs in results:
        by_label = {r["label"].lower(): r["score"] for r in label_probs}
        bullish = by_label.get("bullish", by_label.get("positive", 0.0))
        bearish = by_label.get("bearish", by_label.get("negative", 0.0))
        scores.append(bullish - bearish)

    ts = [_article_dt(a) for a in articles]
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
    articles = _fetch_articles(symbol)
    daily = _aggregate_daily(_score_articles(articles))
    return upsert_sentiment(symbol, daily)


def _oldest_stored_ts(symbol: str) -> datetime | None:
    with SessionLocal() as db:
        return db.execute(
            select(func.min(Sentiment.ts)).where(Sentiment.symbol == symbol)
        ).scalar()


def backfill(symbol: str, start: datetime, max_pages: int = 2000) -> int:
    """Backfill sentiment from `start` to now.

    Pages backward via CryptoCompare's `lTs` param (~50 articles/page),
    scoring and upserting *incrementally per page* so partial progress
    survives an interruption or rate limit rather than being lost.

    This endpoint's free tier hard rate-limits at roughly ~100-110 calls —
    confirmed live (Response: "Error", "You are over your rate limit please
    upgrade your account!"). Hitting it stops the backfill *gracefully*
    (logs a warning, returns what was collected) rather than raising, since
    it's an expected, resumable condition, not a bug. If there's already
    sentiment stored for `symbol`, this resumes from the oldest stored date
    instead of re-walking from "now" — otherwise every run would burn most
    of its quota re-covering already-fetched recent days before reaching new
    ground. Just re-run the same command later (the quota resets, cadence
    unconfirmed — try again the next day) to continue further back.
    """
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    start_ts = int(start.timestamp())

    resume_from = _oldest_stored_ts(symbol)
    lts: int | None = None
    if resume_from is not None:
        resume_ts = int(resume_from.replace(tzinfo=timezone.utc).timestamp())
        if resume_ts > start_ts:
            lts = resume_ts - 1
            logger.info(
                "Resuming sentiment backfill for %s from %s (oldest already stored), "
                "toward requested start %s",
                symbol, resume_from.isoformat(), start.isoformat(),
            )
    if lts is None:
        logger.info("Backfilling sentiment for %s from %s", symbol, start.isoformat())

    total = 0
    floor_ts: int | None = None
    page = 0
    for page in range(max_pages):
        try:
            articles = _fetch_articles(symbol, lts=lts)
        except RateLimitError as exc:
            logger.warning(
                "Stopping at page %d: %s. This is expected once the free-tier quota "
                "is hit, not a bug — re-run the same command later to continue; it "
                "resumes from the oldest date already stored (currently %s).",
                page, exc, _oldest_stored_ts(symbol),
            )
            break

        if not articles:
            logger.info("Reached the end of the archive at page %d", page)
            break

        oldest_ts = articles[-1]["published_on"]
        if floor_ts is not None and oldest_ts >= floor_ts:
            logger.warning("Pagination stalled (oldest ts didn't advance); stopping at page %d", page)
            break
        floor_ts = oldest_ts

        daily = _aggregate_daily(_score_articles(articles))
        total += upsert_sentiment(symbol, daily)

        if oldest_ts <= start_ts:
            logger.info("Reached requested start date at page %d", page)
            break
        lts = oldest_ts - 1

    logger.info("Sentiment backfill for %s: %d rows upserted across %d page(s)", symbol, total, page + 1)
    return total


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

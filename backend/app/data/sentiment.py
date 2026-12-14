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
    """Store yesterday's sentiment for `symbol`, the newest complete UTC day (scheduler tick).

    Crawls from the newest article back past the start of yesterday. Today
    is still filling up, so it isn't stored; older holes are `fill_gaps`'s job.
    """
    symbol = symbol or settings.base_symbol
    logger.info("Ingesting latest sentiment for %s", symbol)
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows, _, _ = _crawl_back(symbol, None, int(today.timestamp()) - 86_400, max_pages=20)
    return rows


def _oldest_stored_ts(symbol: str) -> datetime | None:
    with SessionLocal() as db:
        return db.execute(
            select(func.min(Sentiment.ts)).where(Sentiment.symbol == symbol)
        ).scalar()


def _utc_day(ts: pd.Series) -> pd.Series:
    return pd.to_datetime(ts, utc=True).dt.floor("D").dt.tz_localize(None)


def _save_days(symbol: str, scored: pd.DataFrame | None, before: pd.Timestamp) -> int:
    """Aggregate scored articles per UTC day and store the days before `before`."""
    if scored is None or scored.empty:
        return 0
    daily = _aggregate_daily(scored)
    return upsert_sentiment(symbol, daily[daily["ts"] < before])


def _crawl_back(symbol: str, lts: int | None, stop_ts: int, max_pages: int) -> tuple[int, int, bool]:
    """Page backward from `lts` (None = newest) until reaching `stop_ts`.

    Stores a day only once the crawl has paged past its start. Rows are
    insert-only, so a day saved from the first page that reached it would
    keep that partial count for good. Before 2026-12-14 that happened to
    every day split across two pages, and to every day with more than one
    page (50 articles) of news. For the same reason today, which is still
    filling up, is never stored. Days are stored as they complete, so a rate
    limit or interruption loses only the day in progress; the next run
    fetches it again. Returns (rows upserted, pages fetched, rate_limited).
    Shared by `backfill` (extends the oldest edge), `fill_gaps` (repairs
    holes left while the backend was down) and `ingest_latest`.
    """
    total = 0
    pages = 0
    floor_ts: int | None = None
    today = pd.Timestamp.now(tz="UTC").floor("D").tz_localize(None)
    pending: pd.DataFrame | None = None  # scored articles of days not complete yet
    for _ in range(max_pages):
        try:
            articles = _fetch_articles(symbol, lts=lts)
        except RateLimitError as exc:
            logger.warning(
                "Stopping after %d page(s): %s. This is expected once the free-tier "
                "quota is hit, not a bug — the next run resumes where this one stopped.",
                pages, exc,
            )
            return total, pages, True
        pages += 1

        if not articles:
            logger.info("Reached the end of the archive at page %d", pages)
            # Nothing older exists, so the day held back is complete too.
            total += _save_days(symbol, pending, before=today)
            break

        oldest_ts = articles[-1]["published_on"]
        if floor_ts is not None and oldest_ts >= floor_ts:
            logger.warning("Pagination stalled (oldest ts didn't advance); stopping at page %d", pages)
            break
        floor_ts = oldest_ts

        scored = _score_articles(articles)
        if pending is not None and not pending.empty:
            scored = pd.concat([pending, scored], ignore_index=True)
        # Days after the oldest article's day are complete. That day itself
        # may continue on the next page, so hold it back.
        oldest_day = pd.Timestamp(oldest_ts, unit="s").floor("D")
        complete = _utc_day(scored["ts"]) > oldest_day
        total += _save_days(symbol, scored[complete], before=today)
        pending = scored[~complete]

        if oldest_ts <= stop_ts:
            break
        lts = oldest_ts - 1
    return total, pages, False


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

    Note this only ever extends the *oldest* edge. Holes newer than that
    (e.g. days the backend was down) are `fill_gaps`'s job.
    """
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    start_ts = int(start.timestamp())

    resume_from = _oldest_stored_ts(symbol)
    lts: int | None = None
    if resume_from is not None:
        resume_ts = int(resume_from.replace(tzinfo=timezone.utc).timestamp())
        if resume_ts <= start_ts:
            logger.info("Sentiment for %s already reaches %s; nothing to backfill", symbol, start.date())
            return 0
        lts = resume_ts - 1
        logger.info(
            "Resuming sentiment backfill for %s from %s (oldest already stored), "
            "toward requested start %s",
            symbol, resume_from.isoformat(), start.isoformat(),
        )
    else:
        logger.info("Backfilling sentiment for %s from %s", symbol, start.isoformat())

    total, pages, _ = _crawl_back(symbol, lts, start_ts, max_pages)
    logger.info("Sentiment backfill for %s: %d rows upserted across %d page(s)", symbol, total, pages)
    return total


def find_gaps(days: list[datetime], today: datetime) -> list[tuple[datetime, datetime]]:
    """Missing stretches between stored days, most recent first.

    `days` are stored UTC day buckets (naive or aware); `today` is the
    current UTC day. Each gap is (last day present before it, first day
    present after it) — with `today` standing in as the upper edge when
    the newest stored day is older than yesterday. Pure function, so the
    gap logic is testable without a DB.
    """
    norm = sorted({d.replace(tzinfo=None) for d in days})
    if not norm:
        return []
    today = today.replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
    # Interior holes need >= 2 missing days: a lone missing day is usually a
    # genuinely newsless day (more likely in 2015-era data), and re-crawling
    # it every run would waste quota forever. The edge up to today is always
    # filled, since that's where recent features come from.
    gaps = [(a, b) for a, b in zip(norm, norm[1:]) if (b - a).days > 2]
    if (today - norm[-1]).days > 1:
        gaps.append((norm[-1], today))
    return list(reversed(gaps))


def fill_gaps(symbol: str, max_pages: int = 500) -> int:
    """Re-crawl holes inside the stored range, newest hole first.

    The daily tick only fetches the newest page, and `backfill` only extends
    the oldest edge — so any stretch the backend was down for (scheduler
    not running) would otherwise stay empty forever. Each hole is crawled
    backward from its newer edge; if the quota runs out mid-hole, the part
    already filled shrinks it, so the next run picks up the remainder.
    """
    with SessionLocal() as db:
        days = list(db.execute(select(Sentiment.ts).where(Sentiment.symbol == symbol)).scalars())

    gaps = find_gaps(days, datetime.now(timezone.utc))
    if not gaps:
        return 0
    logger.info(
        "Filling %d sentiment gap(s) for %s; newest: %s -> %s",
        len(gaps), symbol, gaps[0][0].date(), gaps[0][1].date(),
    )

    total = 0
    budget = max_pages
    for older, newer in gaps:
        if budget <= 0:
            break
        today = datetime.now(timezone.utc).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
        # Upper edge is today -> start from the newest page; otherwise just
        # below the first day already present after the hole.
        lts = None if newer >= today else int(newer.replace(tzinfo=timezone.utc).timestamp()) - 1
        # Stop once we've reached into the last day present before the hole.
        stop_ts = int(older.replace(tzinfo=timezone.utc).timestamp()) + 86_400
        rows, pages, rate_limited = _crawl_back(symbol, lts, stop_ts, budget)
        total += rows
        budget -= pages
        if rate_limited:
            break

    logger.info("Sentiment gap fill for %s: %d rows upserted", symbol, total)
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

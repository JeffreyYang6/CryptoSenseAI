"""Background job scheduler.

Runs the recurring pipeline: ingest latest candles -> generate prediction ->
(optionally) execute a trade. Uses APScheduler running inside the app process.

NOTE (see CLAUDE.md): APScheduler runs in-process, so running >1 backend
replica would cause duplicate job fires (duplicate trades). For a single
instance this is fine; switch to a dedicated process or Celery beat before
scaling out.

APScheduler is an optional dependency right now and imported lazily so the app
still boots without it installed.
"""
from __future__ import annotations

from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_scheduler: Optional[object] = None  # APScheduler BackgroundScheduler instance


def _run_pipeline() -> None:
    """One scheduled tick: ingest -> predict -> (paper/live) execute."""
    logger.info("Scheduler tick: running daily pipeline for %s", settings.base_symbol)
    # TODO: from app.data.ingestion import ingest_latest; ingest_latest(...)

    from app.data.sentiment import ingest_latest as ingest_latest_sentiment

    try:
        ingest_latest_sentiment(settings.base_symbol)
    except Exception:  # pragma: no cover - don't let sentiment failures kill the tick
        logger.exception("Sentiment ingestion failed; continuing")

    # TODO: from app.models.predictor import Predictor; signal = predictor.predict_latest()
    # TODO: route signal to executor (paper if not settings.live_trading)


def _crawl_sentiment_backward() -> None:
    """Chip away at historical sentiment coverage, a bit further back each day.

    CryptoCompare's news endpoint free tier hard rate-limits at roughly
    ~100-110 calls (confirmed live: Response "Error", "You are over your
    rate limit please upgrade your account!"). `backfill` resumes from the
    oldest date already stored and stops gracefully once it hits that wall,
    so calling this once a day slowly builds real historical coverage
    without any manual re-running — see docs/future-directions.md.
    """
    from datetime import datetime, timezone

    from app.data.sentiment import backfill

    target = datetime.fromisoformat(settings.sentiment_backfill_start).replace(tzinfo=timezone.utc)
    try:
        backfill(settings.base_symbol, start=target, max_pages=500)
    except Exception:  # pragma: no cover - don't let this fail the scheduler
        logger.exception("Sentiment backward crawl failed; continuing")


def start_scheduler() -> None:
    """Start the background scheduler. Call from the FastAPI lifespan startup."""
    global _scheduler
    if _scheduler is not None:
        logger.warning("Scheduler already started")
        return

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.warning(
            "APScheduler not installed; scheduler disabled. "
            "Add `apscheduler` to requirements.txt to enable."
        )
        return

    scheduler = BackgroundScheduler(timezone="UTC")
    # Daily, shortly after the UTC daily candle closes.
    scheduler.add_job(
        _run_pipeline,
        CronTrigger(hour=0, minute=5),
        id="daily_pipeline",
        replace_existing=True,
    )
    # Separate, slightly offset job: crawls sentiment history backward one
    # rate-limit's worth per day. Kept separate from daily_pipeline so its
    # (heavier, CPU-bound) model loading doesn't bunch up with the main tick.
    scheduler.add_job(
        _crawl_sentiment_backward,
        CronTrigger(hour=0, minute=15),
        id="sentiment_backfill_crawl",
        replace_existing=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "Scheduler started (daily_pipeline @ 00:05 UTC, sentiment_backfill_crawl @ 00:15 UTC)"
    )


def stop_scheduler() -> None:
    """Stop the scheduler. Call from the FastAPI lifespan shutdown."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)  # type: ignore[attr-defined]
        _scheduler = None
        logger.info("Scheduler stopped")

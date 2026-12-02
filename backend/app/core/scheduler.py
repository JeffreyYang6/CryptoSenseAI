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

    from app.data.ingestion import ingest_latest as ingest_latest_candles
    from app.data.sentiment import ingest_latest as ingest_latest_sentiment

    try:
        ingest_latest_candles(settings.base_symbol)
    except Exception:  # pragma: no cover - keep going so sentiment still updates
        logger.exception("Candle ingestion failed; continuing")

    if settings.sentiment_jobs_enabled:
        try:
            ingest_latest_sentiment(settings.base_symbol)
        except Exception:  # pragma: no cover - don't let sentiment failures kill the tick
            logger.exception("Sentiment ingestion failed; continuing")

    _trade()


def _trade() -> None:
    """Predict from the just-closed candle and route it to the executor."""
    from app.trading.executor import run_tick

    run_tick(settings.base_symbol)  # logs and swallows its own errors


def _crawl_sentiment_backward() -> None:
    """Chip away at historical sentiment coverage, a bit further back each day.

    CryptoCompare's news endpoint free tier hard rate-limits at roughly
    ~100-110 calls (confirmed live: Response "Error", "You are over your
    rate limit please upgrade your account!"). `backfill` resumes from the
    oldest date already stored and stops gracefully once it hits that wall,
    so calling this once a day slowly builds real historical coverage
    without any manual re-running — see docs/future-directions.md.

    Holes *inside* the stored range (days the backend was down) are filled
    first: recent sentiment feeds live predictions, so it's worth more of
    the daily quota than 2015-era history.
    """
    from datetime import datetime, timezone

    from app.data.sentiment import backfill, fill_gaps

    if not settings.sentiment_jobs_enabled:
        logger.info("Sentiment jobs disabled (SENTIMENT_JOBS_ENABLED=false); skipping backward crawl")
        return
    target = datetime.fromisoformat(settings.sentiment_backfill_start).replace(tzinfo=timezone.utc)
    try:
        fill_gaps(settings.base_symbol, max_pages=500)
        backfill(settings.base_symbol, start=target, max_pages=500)
    except Exception:  # pragma: no cover - don't let this fail the scheduler
        logger.exception("Sentiment backward crawl failed; continuing")


def _startup_catchup() -> None:
    """Close any gaps left while the backend was off: candles, then sentiment."""
    from app.data.ingestion import ingest_latest as ingest_latest_candles

    logger.info("Startup catch-up: refreshing candles and sentiment coverage")
    try:
        ingest_latest_candles(settings.base_symbol)
    except Exception:  # pragma: no cover
        logger.exception("Startup candle catch-up failed; continuing")
    # Trade before the slow sentiment crawl: if the backend was off at 00:05,
    # today's decision still happens. No-op if today's candle was handled.
    _trade()
    _crawl_sentiment_backward()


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

    # coalesce + a generous misfire grace: on a laptop, the process is often
    # asleep at 00:05/00:15 UTC. APScheduler's default grace is 1 second, so
    # a wake-up minutes later silently skipped the day's run — one reason
    # sentiment coverage stalled. With this, a late wake still runs it once.
    scheduler = BackgroundScheduler(
        timezone="UTC",
        job_defaults={"coalesce": True, "misfire_grace_time": 6 * 60 * 60},
    )
    # Daily, shortly after the UTC daily candle closes. The explicit timezone
    # matters: a CronTrigger built directly uses the machine's local zone,
    # not the scheduler's, so without it this fired at 00:05 *local* time.
    scheduler.add_job(
        _run_pipeline,
        CronTrigger(hour=0, minute=5, timezone="UTC"),
        id="daily_pipeline",
        replace_existing=True,
    )
    # Separate, slightly offset job: crawls sentiment history backward one
    # rate-limit's worth per day. Kept separate from daily_pipeline so its
    # (heavier, CPU-bound) model loading doesn't bunch up with the main tick.
    scheduler.add_job(
        _crawl_sentiment_backward,
        CronTrigger(hour=0, minute=15, timezone="UTC"),
        id="sentiment_backfill_crawl",
        replace_existing=True,
    )
    # Catch-up on startup. The job store is in-memory, so runs missed while
    # the backend was *off* (not just asleep) are never replayed — without
    # this, coverage only advanced if the server happened to be up at 00:15.
    # Delayed slightly so app startup isn't competing with model loading.
    from datetime import datetime, timedelta, timezone

    from apscheduler.triggers.date import DateTrigger

    scheduler.add_job(
        _startup_catchup,
        DateTrigger(run_date=datetime.now(timezone.utc) + timedelta(seconds=30)),
        id="startup_catchup",
        replace_existing=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "Scheduler started (daily_pipeline @ 00:05 UTC, sentiment_backfill_crawl @ 00:15 UTC, "
        "startup catch-up in 30s)"
    )


def stop_scheduler() -> None:
    """Stop the scheduler. Call from the FastAPI lifespan shutdown."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)  # type: ignore[attr-defined]
        _scheduler = None
        logger.info("Scheduler stopped")

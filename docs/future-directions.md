# Future directions (parked, not scheduled)

Ideas surfaced during model work that are worth revisiting later but are
explicitly **not** next — see [CLAUDE.md](../CLAUDE.md) for the active plan
(sentiment analysis, step 6, is next).

## Volatility / options trading (parked until after sentiment)

**Idea:** instead of (or alongside) predicting BTC *direction*, predict BTC
*volatility* and trade that view via options/vol instruments, rather than
spot buy/sell.

**Why this looked promising:**
- Directional prediction (the current model) has repeatedly shown ~no edge
  across several honest tests — more features, finer walk-forward fold
  granularity, longer (3-day) horizon. See the `model-baseline-findings`
  history for details.
- Volatility clustering (GARCH-type effects) is one of the most robust,
  reproducible stylized facts in quantitative finance — much more robust than
  short-horizon directional predictability.
- Suggestive evidence already in this project's own data: `bb_width_20`
  (a volatility feature) was the single most important feature in *every*
  walk-forward fold of the direction model, even though direction itself
  didn't show a reliable edge. That points at volatility regime being more
  structured/forecastable than direction, at least for this feature set.

**Important nuance — this is not a free upgrade:**
Forecasting "vol will rise" isn't enough to profit on an options desk;
options are priced off *implied* vol, so the edge has to be a mismatch
between your realized-vol forecast and the market's already-priced-in
implied vol (e.g. Deribit's DVOL). That means the eventual ML target would be
something like "forecasted realized vol vs. current implied vol," which
needs an IV data source — comparable scope to the sentiment pipeline, not a
small add-on.

**Market landscape (checked 2026-08-05):**
- Deribit is the dominant venue — ~55% of BTC options volume, ~49% of the
  total crypto options market — and publishes **DVOL**, a native BTC/ETH
  implied-volatility index (crypto's rough equivalent of VIX), plus DVOL
  futures for trading vol directly without managing option Greeks.
- CME also lists BTC/ETH options (lower volume, more institutional/regulated).
- **Kraken** (our planned exchange) launched USD-settled, European-style
  BTC/ETH options on Kraken Pro in **July 2026**, integrated into the same
  portfolio-margin account as spot/futures — but access is currently
  **RFQ-only, gated to eligible professional/institutional clients**; retail
  and EU access is planned for later in 2026 but isn't open yet. Deribit is
  the practically-accessible venue today.

**Before committing any infra to this:** validate cheaply first using data
already on hand — reformulate a target as "will realized volatility over the
next N days be higher or lower than now" and run it through the existing
walk-forward harness (`scripts/evaluate.py` / `app/models/trainer.py`). No new
data source needed for that first check. Only invest in an IV data pipeline
(Deribit DVOL API) and options execution if that shows a real, robust edge —
the same standard we've held the direction model to.

**Decision (2026-08-05):** parked. Sentiment analysis (plan step 6) goes
first; revisit this after.

## Sentiment (plan step 6) — data source history

**Data source:** CryptoCompare News API (`app/data/sentiment.py`), scored
with a pretrained crypto-sentiment model (`ElKulako/cryptobert`), not an LLM
or a lexicon.

**First attempt (2026-08-15): CryptoPanic — abandoned.** CryptoPanic's posts
API turned out to be a rolling *current* feed with no historical date-range
query param, even on paid tiers — no way to backfill years of news the way
`scripts/backfill.py` backfills candles. Built the full pipeline against it
anyway (ingestion, DB table, feature merge, training/inference wiring) on the
theory that every day of delayed live collection would be unrecoverable.

**Switched to CryptoCompare News (2026-08-20).** Same provider/key already
used for OHLCV (`CRYPTOCOMPARE_API_KEY`, no separate signup) — and it has a
real historical archive: verified live via its `lTs` ("less than timestamp")
backward-pagination param reaching genuine 2013-era articles, comfortably
covering the full candle history. This removes the provisional-verdict
caveat that applied under CryptoPanic — `scripts/backfill_sentiment.py` can
now build real historical coverage, so `scripts/evaluate.py`'s
`--no-sentiment` A/B comparison can be walk-forward validated across regimes
the same way the price-only baseline in `model-baseline-findings` was.
Caveat: a full multi-year backfill is a lot of requests plus CPU-bound
scoring (one HF model call per headline) — expect it to take a while, and
prefer widening `--start` incrementally over pulling everything in one run.

**Real rate limit discovered running the first live backfill (2026-08-20):**
this endpoint hard-limits at roughly ~100-110 calls (`Response: "Error"`,
`Type: 99`, "You are over your rate limit please upgrade your account!") —
not just the soft/informational `HasWarning` flag it shows earlier. One
backfill run crawled back only ~1 month (2026-07-22) before hitting it.
Considered (and rejected) creating multiple accounts to route around this —
against ToS and risks the real key getting banned too. Fixed `backfill()` to
(a) distinguish a real rate-limit error from "reached the end of the
archive" (previously conflated — it silently stopped early, thinking it was
done) and (b) resume from the oldest date already stored instead of
re-walking from "now" every run. Added a second daily scheduler job
(`sentiment_backfill_crawl`, 00:15 UTC, alongside the existing
`daily_pipeline`) that calls `backfill` toward `SENTIMENT_BACKFILL_START`
(default `2015-01-01`, matching the earliest stored candle) — each day it
pushes a little further back and stops gracefully when rate-limited, so full
historical coverage builds up on its own over some weeks without manual
re-running.

**Crawl stalled, then fixed (2026-11-06):** coverage never moved past
2026-07-22 → 2026-08-20. Three causes:
1. The crawl only ran if the backend happened to be up at 00:15 UTC. The
   job store is in-memory, so runs missed while it was off were never
   replayed, and APScheduler's default 1-second misfire grace also dropped
   runs when the laptop woke up late.
2. `backfill` only extends the *oldest* edge, and the daily tick only
   fetches the newest page. Days the backend was down (2026-08-21 onward)
   would have stayed empty forever.
   (Also: both cron jobs actually ran at 00:05/00:15 *local* time, because
   a directly-built `CronTrigger` ignores the scheduler's UTC timezone.
   They are now pinned to UTC.)
3. Candle ingestion had the same blind spot: the daily tick wasn't wired up
   at all, and a live fetch only covers the last ~30 days.

Fixes:
- The scheduler now uses coalesce plus a 6h misfire grace, and runs a
  catch-up job (candles, then sentiment) 30s after every startup.
- New `fill_gaps` re-crawls holes inside the stored range, newest first,
  before `backfill` spends the rest of the quota. A lone missing day is
  skipped as most likely newsless, so it can't burn quota every run.
- `ingest_latest` for candles catches up from the newest stored candle and
  overwrites the re-fetched window, so the still-forming daily candle gets
  its final values.

Coverage still only grows while the backend runs. The dashboard's
"Sentiment history" tile shows progress and the queued gaps
(`GET /api/v1/sentiment/coverage`).

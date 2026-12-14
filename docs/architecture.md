# Architecture

How the pieces fit together. For *why* the trading rules are what they are,
see [design.md](./design.md). For setup and commands, see the root
[README](../README.md).

```
CryptoCompare OHLCV ──► app/data/ingestion.py ──► candles ─┐
CryptoCompare News ──► app/data/sentiment.py ──► sentiment ┤   (Postgres on Supabase)
   (scored with cryptobert)                                │
                                                           ▼
                         app/features/engineering.py  (one feature builder for
                                                           │  training and serving)
             scripts/train.py ──► saved_models/<version>/  │
                                         │                 ▼
                                         └──► app/models/predictor.py ──► predictions
                                                           │
                                                           ▼
                         app/trading/executor.py ──► trades (paper) / Kraken (live)

Browser ──► Next.js (frontend/) ──► route handlers ──► FastAPI /api/v1/* ──► same DB
```

Everything runs in one backend process: FastAPI serves the API and
APScheduler runs the jobs in background threads.

## Scheduler jobs

Defined in `app/core/scheduler.py`. All times UTC. Jobs use coalesce and a
6-hour misfire grace, so a laptop that wakes up late still runs a missed job
once.

| Job | When | What it does |
| --- | ---- | ------------ |
| `daily_pipeline` | 00:05 | Ingest the latest candles, store yesterday's news sentiment (if enabled), then run the trading tick. |
| `sentiment_backfill_crawl` | 00:15 | Fill holes inside the stored sentiment range (newest first), then extend history back toward `SENTIMENT_BACKFILL_START`, until CryptoCompare's rate limit stops it. Skipped when `SENTIMENT_JOBS_ENABLED=false`. |
| `startup_catchup` | 30s after start | Catch candles up, run the trading tick (no-op if today's candle was already handled), then run the sentiment crawl. This covers days the backend was off, since the job store is in memory and missed runs aren't replayed. |

There's no intraday refresh job: the daily candle is re-fetched at the next
daily run, which overwrites the last ~30 days so the still-forming candle
gets its final values.

## Data

**Candles** come from CryptoCompare's `histoday` endpoint. `scripts/backfill.py`
loads history (stored from 2015-01-01). `ingest_latest` fetches the recent
window, or catches up from the newest stored candle if the backend was down
for longer than that window. Each candle is keyed by its open time, in UTC.

**Sentiment** comes from CryptoCompare's News API. Each headline is scored
with `ElKulako/cryptobert` as P(bullish) − P(bearish), then averaged per UTC
day into `score` (−1..+1) and `sample_size`. The model loads lazily on first
use, so torch only costs memory when a sentiment job actually runs. Only
complete days are stored: the crawl holds a day back until it has paged
past that day's start, and never stores the current UTC day. History
builds up slowly because of the rate limit; see the sentiment section of
[future-directions.md](./future-directions.md).

On the Render free tier the sentiment jobs are off (torch doesn't fit), and
`.github/workflows/collect-sentiment.yml` runs `scripts/collect_sentiment.py`
on GitHub Actions instead: yesterday, then gaps, then further back. It runs
after each "Wake backend" run, so the backend fetches its candles before
this job spends the shared CryptoCompare rate limit.

## Model lifecycle

- **Features** (`app/features/engineering.py`): 20 price/volume features
  (returns over 1–30 days, SMAs and ratios, RSI, MACD histogram, volatility,
  ATR, Bollinger width/position, volume ratios) plus 3 sentiment features
  (`sentiment_score`, `sentiment_sample_size`, `has_news`). Sentiment is
  joined with a 1-day as-of tolerance; days without news get score 0 and
  `has_news = 0`.
- **Labels** (`app/features/labels.py`): next-day return above +1% = BUY,
  below −1% = SELL, otherwise HOLD.
- **Training** (`app/models/trainer.py::train`): StandardScaler + XGBoost,
  time-ordered 80/20 split (no shuffling). Saves the model, its feature
  list, test metrics and the train/test cutoff dates.
- **Evaluation** (`walk_forward_validate`, via `scripts/evaluate.py`):
  expanding-window folds, each compared with an always-predict-the-majority
  baseline (the "edge") and with buy-and-hold. Saves nothing.
- **Registry** (`app/models/registry.py`): `saved_models/<version>/` holds
  `model.joblib` and `meta.json`; `saved_models/current.txt` names the one
  in use. Models are committed to git, which is how Render gets them.
- **Serving** (`app/models/predictor.py`): builds features from stored
  candles and sentiment and keeps only the columns the loaded model was
  trained on, so older models with fewer features still work. Only closed
  candles are used, never today's still-forming one.

The registered model `20260705_012918` predates the 20-feature set and the
sentiment features: it uses the original 8 price features.

## Trade execution

`app/trading/executor.py::run_tick`, once per day:

1. Load closed candles. Skip if there are none, or if the newest closed
   candle is 2 or more days old (stale data).
2. Predict and store the signal in `predictions`.
3. Stop if the bot is paused (`bot_state.enabled`), or if live mode is
   missing keys, `MAX_POSITION_USD` or `STOP_LOSS_PCT`.
4. Skip if a trade already exists for this candle and mode.
5. Rebuild the position from the `trades` table, then decide: stop-loss
   exit first, then SELL exits, BUY enters when flat, HOLD keeps the
   position.
6. Paper: fill at the candle's close and charge `PAPER_FEE`. Live: Kraken market
   order (or a validate-only check), wait for the fill, record it.

A lock serializes ticks within the process, and the unique constraint on
`trades (symbol, ts, paper)` blocks a second trade on the same candle even
across processes. The result of the last tick is kept in memory and shown
on the dashboard.

## Database tables

Created on startup by `app/db/migrations/init_db.py::ensure_schema`, which
also adds columns that newer code expects (there's no Alembic yet).

| Table | Key | Holds |
| ----- | --- | ----- |
| `candles` | `(symbol, ts)` | Daily OHLCV, `ts` = candle open time (UTC) |
| `sentiment` | `(symbol, ts)` | Daily mean headline score and article count |
| `predictions` | `id`; unique `(symbol, ts, model_version)` | Every signal the bot computed |
| `trades` | `id`; unique `(symbol, ts, paper)` | Paper and live fills, with fee, reason (`signal` / `stop_loss`) and Kraken txid |
| `bot_state` | `id = 1` | The pause/resume switch. No row means paused. |

## API

All under `/api/v1` except `/health`. Interactive docs at `/docs` on the
backend. `symbol` defaults to `BASE_SYMBOL`.

| Method | Path | Returns |
| ------ | ---- | ------- |
| GET | `/health` | `{status, version}` |
| GET | `/candles?symbol&limit` | Stored candles, newest `limit` (default 200, max 5000) |
| GET | `/sentiment?symbol&limit` | Stored daily sentiment, same shape |
| GET | `/sentiment/coverage?symbol` | First/last stored day, day count, and the gaps queued for the crawler |
| GET | `/predict?symbol&model_version` | Signal from the latest closed candle (computed on request, not stored) |
| GET | `/model/status` | Current model version, available versions, feature list, test metrics |
| GET | `/backtest?symbol&model_version&fee` | Equity curve and metrics over all stored history, plus `oos_start` (where the model's training data ends) |
| GET | `/trading/status` | Mode, paused/running, live blockers, position, P&L, last 50 trades, last tick |
| POST | `/trading/enabled` `{enabled}` | Pause or resume. Needs `X-API-Key`. |
| POST | `/trading/run` | Run the daily decision now. Needs `X-API-Key`. |

POST endpoints return 403 when `API_SECRET` isn't set on the server and 401
for a wrong key. GET endpoints have no auth.

## Frontend

`frontend/` is a single-page Next.js dashboard (`components/Dashboard.tsx`,
`components/BotPanel.tsx`). The browser never calls FastAPI directly:
`app/api/v1/[...path]/route.ts` and `app/backend-health/route.ts` forward
requests to `BACKEND_URL`, passing through the `X-API-Key` the user typed.
The key is kept in the browser's `localStorage` ("Lock" clears it), never
on the Next server.

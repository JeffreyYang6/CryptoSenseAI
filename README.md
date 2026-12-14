# CryptoSenseAI

AI-assisted BTC trading research: daily price + news-sentiment features, an
ML signal (BUY / SELL / HOLD), backtests, a dashboard, and a trading bot that
runs in paper mode by default (live mode on Kraken is built but off).

See [CLAUDE.md](CLAUDE.md) for the plan and its current status, and
[docs/](docs/README.md) for architecture and design notes.

> **The model has no proven edge yet.** Walk-forward tests match a naive
> baseline (see [docs/future-directions.md](docs/future-directions.md)).
> Don't trade real money with it.

## Repo layout

```
backend/                FastAPI app, scheduler, ML, trading bot
  app/api/routes/       HTTP endpoints (/api/v1/...)
  app/core/             config (env vars), logging, scheduler jobs
  app/data/             candle + news-sentiment ingestion (CryptoCompare)
  app/features/         feature engineering, labels, data cleaning
  app/models/           training, walk-forward eval, registry, predictor
  app/trading/          executor (paper/live) + Kraken client
  scripts/              backfill, train, evaluate (run as `python -m scripts.<name>`)
  saved_models/         trained models, committed; current.txt names the live one
frontend/               Next.js dashboard; proxies API calls to the backend
docs/                   architecture, design decisions, findings
render.yaml             Render blueprint for the backend
.github/workflows/      daily wake-up ping for Render's free tier
```

## Running locally

1. **`backend/.env`** (gitignored, so recreate it on each machine) with:
   ```
   DATABASE_URL=postgresql+psycopg2://<user>:<password>@<host>:5432/postgres?sslmode=require
   CRYPTOCOMPARE_API_KEY=...
   API_SECRET=<long random string>   # only needed to control the bot from the dashboard
   ```
   The database is hosted on Supabase: copy the **Session pooler** connection
   string from the project's Connect dialog and change the `postgresql://`
   prefix to `postgresql+psycopg2://`. Without `DATABASE_URL`, the app falls
   back to a local Postgres on `localhost:5432` (see `backend/app/core/config.py`).
   Supabase's free tier pauses idle projects: if the connection fails, check
   that the project is active.
2. **Backend** (FastAPI + scheduler, port 8000):
   ```sh
   cd backend
   python -m venv venv && venv/Scripts/pip install -r requirements.txt   # once
   venv/Scripts/python -m uvicorn app.main:app --reload
   ```
   Tables are created on startup. About 30s later, a catch-up job fills
   candle and sentiment gaps left while it was off and runs the day's
   trading decision. Keep it running so the daily jobs (00:05 / 00:15 UTC)
   fire. Interactive API docs: http://127.0.0.1:8000/docs.
3. **Frontend** (Next.js, port 3000):
   ```sh
   cd frontend
   npm install   # once
   npm run dev
   ```
   API calls are proxied to the backend. Set `BACKEND_URL` if it isn't on
   `http://127.0.0.1:8000`.

## Common tasks

Run these from `backend/` with the venv's Python (`venv/Scripts/python` on
Windows). They use the database in `backend/.env`.

| Task | Command |
| ---- | ------- |
| Backfill candles (empty DB) | `python -m scripts.backfill --start 2015-01-01` |
| Train and register a model | `python -m scripts.train` (add `--no-sentiment` for price features only) |
| Walk-forward evaluation (saves nothing) | `python -m scripts.evaluate --fee 0.004` (`--no-sentiment`, `--binary`, `--horizon N`, `--splits N`) |
| Backfill news sentiment | `python -m scripts.backfill_sentiment --start 2024-01-01` |
| Tests | `python -m pytest` |

`train` saves to `backend/saved_models/<version>/` and points `current.txt`
at it. Render deploys from git, so **commit the new model folder and
`current.txt`** or the deployed backend keeps the old model.

Sentiment backfill is rate-limited: CryptoCompare's news endpoint cuts off
after roughly 100 calls, so one run covers about a month. The scheduler's
daily crawl continues where it stopped (see
[docs/future-directions.md](docs/future-directions.md)).

## Trading bot

The daily job (00:05 UTC, and on startup if it was missed) predicts from the
just-closed candle and hands the signal to `app/trading/executor.py`. It's
long/flat, the same rule as the backtest. It never trades twice on one
candle, and it skips if the newest closed candle is more than a day old.

The bot starts **paused**. Resume or pause it from the dashboard by entering
`API_SECRET`. "Run now" runs today's decision on demand (still at most one
trade per candle). The dashboard can't switch between paper and live: only
the server's env can.

```
API_SECRET=<long random string>   # required to control the bot from the dashboard
# Paper mode (default)
PAPER_STARTING_CASH=10000
PAPER_FEE=0.004                   # simulated fee per fill
MAX_POSITION_USD=                 # optional in paper; unset = use all paper cash
STOP_LOSS_PCT=                    # optional in paper, e.g. 0.08 = exit 8% below entry
# Live mode: real orders on Kraken
LIVE_TRADING=true
KRAKEN_API_KEY=...                # permissions: query funds/orders, create orders. Withdrawals OFF.
KRAKEN_API_SECRET=...
MAX_POSITION_USD=100              # required for live
STOP_LOSS_PCT=0.08                # required for live
KRAKEN_VALIDATE_ONLY=true         # Kraken checks each order but doesn't place it; remove to go live
```

Live mode only ever sells BTC the bot bought itself (tracked in `trades`), so
other BTC in the Kraken account is left alone. The stop-loss is checked once
a day at the daily close, not intraday.

Other settings (all optional): `BASE_SYMBOL` (default `BTC/USD`, the only
pair supported so far), `SENTIMENT_JOBS_ENABLED` (default `true`),
`SENTIMENT_BACKFILL_START` (default `2015-01-01`), `SENTIMENT_MODEL_NAME`
(default `ElKulako/cryptobert`), `LOG_LEVEL`. All are read in
`backend/app/core/config.py`.

## Deploying (Render + Vercel)

Backend on Render (`render.yaml`), frontend on Vercel, DB stays on Supabase.

1. **Render:** New → Blueprint → pick this repo. Fill in `DATABASE_URL` (the
   Supabase *session pooler* string), `CRYPTOCOMPARE_API_KEY` and `API_SECRET`.
   Keep it at **one instance**: each instance runs its own scheduler.
2. **Vercel:** import the repo with root directory `frontend`, and set
   `BACKEND_URL=https://<your-service>.onrender.com`.
3. **Free tier only:** Render's free instance sleeps after ~15 min idle, and the
   scheduler sleeps with it. Add a repo variable `BACKEND_URL` (Settings →
   Secrets and variables → Actions → Variables) so
   `.github/workflows/wake-backend.yml` wakes it daily at 00:20 UTC; the
   startup catch-up then runs that day's tick. Sentiment jobs are off
   (`SENTIMENT_JOBS_ENABLED=false`) because torch doesn't fit in 512 MB.
   `.github/workflows/collect-sentiment.yml` collects sentiment on GitHub
   Actions instead, right after each wake-up. Add repo secrets
   `DATABASE_URL` and `CRYPTOCOMPARE_API_KEY` (same Settings page, Secrets
   tab) for it.
4. Open the Vercel URL, enter `API_SECRET` in the Trading bot panel and
   press **Resume bot** to start paper trading.

On a paid plan: remove the workflow, and set `SENTIMENT_JOBS_ENABLED=true`
if the instance has at least 2 GB of RAM.

The backend's read endpoints have no auth, so anyone with the Render URL can
see prices, signals and paper trades. Only bot control needs `API_SECRET`.

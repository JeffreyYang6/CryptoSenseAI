# CryptoSenseAI

AI-assisted BTC trading research: daily price + news-sentiment features, an
ML signal (BUY / SELL / HOLD), backtests, and a read-only dashboard. See
[CLAUDE.md](CLAUDE.md) for the plan and [docs/](docs/README.md) for design notes.

## Running locally

1. **`backend/.env`** (gitignored, so recreate it on each machine) with:
   ```
   DATABASE_URL=postgresql+psycopg2://<user>:<password>@<host>:5432/postgres?sslmode=require
   CRYPTOCOMPARE_API_KEY=...
   ```
   The database is hosted on Supabase: copy the **Session pooler** connection
   string from the project's Connect dialog and change the `postgresql://`
   prefix to `postgresql+psycopg2://`. Without `DATABASE_URL`, the app falls
   back to a local Postgres on `localhost:5432` (see `backend/app/core/config.py`).
2. **Backend** (FastAPI + scheduler, port 8000):
   ```sh
   cd backend
   python -m venv venv && venv/Scripts/pip install -r requirements.txt   # once
   venv/Scripts/python -m uvicorn app.main:app --reload
   ```
   About 30s after startup, a catch-up job fills candle and sentiment gaps
   left while it was off. Keep it running so the daily jobs (00:05 / 00:15
   UTC) fire.
3. **Frontend** (Next.js, port 3000):
   ```sh
   cd frontend
   npm install   # once
   npm run dev
   ```
   API calls are proxied to the backend. Set `BACKEND_URL` if it isn't on
   `http://127.0.0.1:8000`.

Tests: `cd backend && venv/Scripts/python -m pytest`.

## Trading bot

The daily job (00:05 UTC, and on startup if it was missed) predicts from the
just-closed candle and hands the signal to `app/trading/executor.py`. It's
long/flat, the same rule as the backtest. It never trades twice on one
candle, and it skips if the newest closed candle is more than a day old.

The bot starts **paused**. Resume or pause it from the dashboard by entering
`API_SECRET`. The dashboard can't switch between paper and live: only the
server's env can.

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

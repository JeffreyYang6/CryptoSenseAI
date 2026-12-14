# Crypto trading app

AI-powered crypto trading system that uses sentiment analysis, 
historical data, and ML models to predict short-term price 
movements (daily for now) and automate buy/sell execution.

## Plan
1. Setup data pipeline first for BTC
2. Train ML model and backtest
3. Setup a frontend for BTC (without option to toggle allow bot to trade or not)
3.5 — Run the bot in dry-run/paper mode
4. Allow bot to auto-trade
5. Add risk control: max position, stop-loss, etc...
6. Add sentimental analysis for BTC and have that factor into the trading signal
7. Scale to rest of coins

Optional: Make this a production app and host

### Status (2026-12-14)

| Step | State |
| ---- | ----- |
| 1. Data pipeline | Done. Daily BTC/USD candles from 2015 (CryptoCompare), with catch-up after downtime. |
| 2. Model + backtest | Done, but **no edge**: walk-forward accuracy matches the naive baseline (see `docs/future-directions.md`). |
| 3. Frontend | Done. Dashboard with price, sentiment, backtest and bot panel. |
| 3.5 Paper mode | Running since 2026-12-14: backend on Render, woken daily by GitHub Actions, bot resumed. No paper trades yet. |
| 4. Auto-trade | Built (`LIVE_TRADING=true` + Kraken keys). Off. Don't turn it on while the model has no edge. |
| 5. Risk control | Minimal: `MAX_POSITION_USD` and `STOP_LOSS_PCT`, checked once a day at the close. Both required for live. |
| 6. Sentiment | Pipeline built. History is too short to test whether it helps, and the current model doesn't use it. |
| 7. More coins | Not started. |

### Deployment notes

Local (dev) vs. production hosting:

| Piece                  | Local (dev)                                  | Production                                         |
| ---------------------- | -------------------------------------------- | -------------------------------------------------- |
| Postgres               | Supabase (same DB, via `DATABASE_URL`)       | Supabase                                           |
| FastAPI + APScheduler  | `uvicorn app.main:app --reload` (port 8000)  | Render, from `render.yaml` (free plan for now)     |
| Next.js frontend       | `npm run dev` (port 3000)                    | Vercel, root directory `frontend`                  |

Prod layout: Vercel (frontend) → FastAPI on Render (backend + scheduler) → Supabase (DB). Connected via env vars (`BACKEND_URL`, `DATABASE_URL`). The browser only talks to the Next app; its route handlers forward to FastAPI. Setup steps are in the README.

Render free tier: the instance sleeps when idle, so `.github/workflows/wake-backend.yml` wakes it daily after the candle closes. It has 512 MB RAM, too little for torch, so sentiment jobs are off there (`SENTIMENT_JOBS_ENABLED=false`). `.github/workflows/collect-sentiment.yml` collects sentiment on GitHub Actions instead, right after each wake-up (needs repo secrets `DATABASE_URL` and `CRYPTOCOMPARE_API_KEY`). Don't also run a backend with sentiment jobs on at the same time: both spend the same CryptoCompare rate limit.

Auth — two separate concerns:
- User login: none (solo bot). Writes to the bot (pause/resume, run now) need the `X-API-Key` header to match `API_SECRET`. The dashboard asks for it. Read endpoints are public: anyone with the backend URL can see prices, signals and trades. Add accounts (JWT, or Clerk/Auth0/Supabase Auth) when multi-user.
- Exchange auth (Kraken keys): needed for live trading only. Keep in `.env` / Render env, scope keys tightly (withdraw OFF).

Scheduler caveat: APScheduler runs inside the app process. Running >1 backend replica = duplicate job fires. A unique constraint on `trades (symbol, ts, paper)` stops a second trade on the same candle, but every other job would still run twice. Keep one instance, or move the scheduler to a single dedicated process / Celery beat before scaling out.

## Stack
- Backend: FastAPI (Python 3.14), APScheduler in-process, SQLAlchemy
- ML: scikit-learn + XGBoost; sentiment scored with a Hugging Face model (`ElKulako/cryptobert`, torch)
- Frontend: Next.js 16 (TypeScript, React 19, Tailwind 4)
- DB: Postgres on Supabase
- Queue: none yet. `celery`/`redis` are in `requirements.txt` but unused.

## Docs
- `README.md`: running locally, common tasks, bot config, deploying
- `docs/architecture.md`: how the pieces fit, scheduler jobs, DB tables, API
- `docs/design.md`: trading decisions (cadence, signal semantics, risk overlay)
- `docs/future-directions.md`: model findings, parked ideas, sentiment data history

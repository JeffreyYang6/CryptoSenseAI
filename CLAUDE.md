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

### Deployment notes

Local (dev) vs. production hosting:

| Piece                  | Local (now)                  | Production (later)                                             |
| ---------------------- | ---------------------------- | -------------------------------------------------------------- |
| TimescaleDB            | Docker on laptop (port 5432) | Managed DB — Timescale Cloud, AWS RDS, Supabase, or Neon       |
| FastAPI + APScheduler  | `fastapi dev` on localhost   | Container/server — Railway, Render, Fly.io (easy) or AWS/VPS   |
| Next.js frontend       | `npm run dev`                | Vercel (near-zero config)                                      |

Typical prod layout: Vercel (frontend) → FastAPI on Railway/Render (backend + scheduler) → Timescale Cloud (DB). Connected via env vars (URLs / connection strings).

Auth — two separate concerns:
- User login: only needed if others use the app. Solo bot can skip real login and protect the API with a single secret/API key. Add accounts (JWT, or Clerk/Auth0/Supabase Auth) when multi-user.
- Exchange auth (Kraken keys): needed the moment we trade, regardless of user login. Keep in `.env`, scope keys tightly (withdraw OFF).

Scheduler caveat: APScheduler runs inside the app process. Running >1 backend replica = duplicate job fires (duplicate trades). For one instance it's fine — but don't scale to multiple replicas without moving the scheduler to a single dedicated process or switching to Celery.

## Stack
- Backend: FastAPI (Python)
- Frontend: Next.js 14 (TypeScript)
- DB: TimescaleDB / Postgres (Undecided right now)
- Queue: Redis/Celery (Undecided right now)

## Docs
For more information, refer to docs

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

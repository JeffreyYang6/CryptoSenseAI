# Docs

Project documentation for CryptoSenseAI.

See the root [CLAUDE.md](../CLAUDE.md) for the plan, its status, the stack
and deployment notes, and the root [README](../README.md) for running
locally, common tasks (backfill, train, evaluate), bot settings and
deploying.

Docs:
- [architecture.md](./architecture.md) — data pipeline, scheduler jobs, model lifecycle, trade execution, DB tables, API endpoints
- [design.md](./design.md) — trading design decisions (cadence, closed candles, signal semantics, risk overlay, paper vs. live, model memory)
- [future-directions.md](./future-directions.md) — model findings (no edge yet), parked ideas (volatility/options), sentiment data-source history and coverage status

The backend also serves interactive API docs at `/docs` (FastAPI).

# CryptoSenseAI frontend

Next.js 16 dashboard for the CryptoSenseAI backend: BTC price, news
sentiment and its backfill coverage, today's model signal, the backtest
against buy-and-hold, and the trading bot panel (pause/resume, run now,
position and trades).

## Run

```sh
npm install   # once
npm run dev   # http://localhost:3000
```

The backend must be running too (see the root [README](../README.md)).

| Env var | Default | Purpose |
| ------- | ------- | ------- |
| `BACKEND_URL` | `http://127.0.0.1:8000` | Where the FastAPI backend is. Read on the server only. |

Other scripts: `npm run build`, `npm run start`, `npm run lint`.

## How it talks to the backend

The browser only calls this Next app. Route handlers forward to
`BACKEND_URL`, so there's no CORS setup and nothing backend-specific in the
client bundle:

- `app/api/v1/[...path]/route.ts`: GET and POST passthrough to `/api/v1/*`.
  POSTs pass along the `X-API-Key` header the user typed in the bot panel.
  The server never adds a key itself.
- `app/backend-health/route.ts`: forwards to `/health` for the "backend
  down" banner.
- `lib/backend.ts`: the shared `forward()`. These are route handlers rather
  than `next.config` rewrites because the rewrite proxy truncated the
  ~0.5 MB `/backtest` response.

## Code

| Path | What |
| ---- | ---- |
| `components/Dashboard.tsx` | The page: tiles, date range and fee filters, price / sentiment / backtest cards |
| `components/BotPanel.tsx` | Trading bot status and controls. The API key is kept in `localStorage`; "Lock" clears it. |
| `components/TimeChart.tsx`, `DataTable.tsx` | Chart and table used by the cards |
| `components/useApi.ts` | Fetch hook with loading/error state |
| `lib/api.ts` | Response types matching the backend |
| `lib/metrics.ts`, `lib/format.ts` | Backtest window stats and number/date formatting |

The "Out-of-sample" date range starts at the model's training cutoff
(`oos_start` from `/backtest`). Earlier rows were in the training set, so
backtest results there flatter the model.

## Deploy

Vercel, with the root directory set to `frontend` and `BACKEND_URL` set to
the Render service URL. See "Deploying" in the root README.

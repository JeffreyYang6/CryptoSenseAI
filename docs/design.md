# Trading design decisions

Decisions locked in before building the executor. See [CLAUDE.md](../CLAUDE.md)
for the overall plan and [README.md](./README.md) for the docs index.

## Cadence: daily decisions, 15-min refresh

Two scheduler jobs at different cadences — don't conflate them:

- **Daily decision job** (`00:05 UTC`, just after the daily candle closes) —
  the only job that produces a signal and trades. One BUY/SELL/HOLD per day.
- **15-min refresh job** — re-fetches the current, still-forming daily candle
  to keep the latest price fresh and the DB warm. Does **not** trade.

`TIMEFRAME=1d` stays fixed. "How often we pull data" (15 min) and "how big each
candle is" (1 day) are independent. Crypto trades 24/7, so the daily candle
boundary is `00:00 UTC` (Kraken convention) — i.e. ~7–8 PM US Eastern, not the
local morning.

Implication for ingestion: the refresh needs `on_conflict_do_update` for the
current candle (today's bar keeps changing), while backfilling finished history
can keep `on_conflict_do_nothing`. See `app/data/ingestion.py`.

## Signal semantics

The model is a **stateless daily classifier**: each day it independently emits
BUY / SELL / HOLD from the latest features. It does not know our position or
entry price.

- **BUY** — enter / stay long.
- **SELL** — exit to flat.
- **HOLD** — **keep the current position** (do nothing).

HOLD-as-keep is chosen to match intuition and to avoid churn/fees from the
signal flickering BUY↔HOLD on a daily strategy. Implemented in
`app/models/evaluator.py::backtest` (BUY enters, SELL exits, HOLD carries the
prior position forward; start flat until the first BUY/SELL). The executor will
follow the same rule when it's built.

## Exits & risk: a separate overlay, not the model's job

The model predicts **direction only**. Capital protection is a separate layer
(plan step 5), because a stateless model will not sell just because price fell
below our entry — it only sells when its *prediction* turns bearish.

```
Model (stateless)        → signal: BUY / SELL / HOLD
Position state (trades)  → am I in? entry price? size?
Risk rules               → stop-loss, max position size
        ↓
Executor                 → decides & places the actual order
```

- The model stays stateless and re-decides fresh each day.
- **Position state** (are we holding? at what entry price?) lives in the
  `trades` table, not the model.
- **Risk rules** (stop-loss, max position) read that state and can override the
  signal — e.g. force an exit when down X% from entry regardless of the signal.

Do not run live before this overlay exists.

## Model memory

Two senses of "memory", opposite answers:

- **Market memory (use past prices to predict):** already handled. Features in
  `app/features/engineering.py` (`return_7d`, `sma_21`, `rsi_14`,
  `volatility_7d`, …) encode a fixed lookback window. No recurrent/sequence
  architecture needed now — daily BTC is data-starved (~5,500 candles ever) and
  LSTMs/transformers would overfit. If we want "more memory", add longer-lookback
  features (`return_30d`, `sma_50`) — same model, no new complexity. Revisit
  sequence models only if the baseline plateaus *and* we move to intraday data.
- **Position memory (does the bot remember what it owns):** yes — but that's the
  trading layer's job (the `trades` table + risk overlay above), not the model's.

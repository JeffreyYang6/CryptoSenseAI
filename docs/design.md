# Trading design decisions

Decisions locked in before building the executor, updated to match what was
built. See [CLAUDE.md](../CLAUDE.md) for the overall plan,
[architecture.md](./architecture.md) for how the code fits together, and
[README.md](./README.md) for the docs index.

## Cadence: one decision a day

- **Daily decision job** (`00:05 UTC`, just after the daily candle closes) —
  the only job that produces a signal and trades. One BUY/SELL/HOLD per day.
- **Startup catch-up** — runs the same decision ~30s after the backend
  starts, so a day the backend was off at 00:05 isn't lost. It's a no-op if
  that candle was already handled.

`TIMEFRAME=1d` stays fixed. Crypto trades 24/7, so the daily candle boundary
is `00:00 UTC` — i.e. ~7–8 PM US Eastern, not the local morning.

An intraday refresh job (re-fetch the forming candle every 15 min) was
planned but not built: nothing needs it, since decisions only use closed
candles. Instead each daily run re-fetches the last ~30 candles and
overwrites them (`on_conflict_do_update`), so the candle that was still
forming last time gets its final values. One-off history backfills use
`on_conflict_do_nothing`. See `app/data/ingestion.py`.

## Closed candles only

Both the bot and `GET /predict` drop the still-forming daily candle before
predicting (`executor.closed_candles`). A candle opened at T counts as closed
from T+1 day. Predicting from today's partial candle would give a signal
that keeps changing until midnight UTC and doesn't match what the model was
trained on.

If the newest closed candle is 2 or more days old, the bot skips the day
rather than trade on stale data.

## Signal semantics

The model is a **stateless daily classifier**: each day it independently emits
BUY / SELL / HOLD from the latest features. It does not know our position or
entry price.

- **BUY** — enter / stay long.
- **SELL** — exit to flat.
- **HOLD** — **keep the current position** (do nothing).

HOLD-as-keep is chosen to match intuition and to avoid churn/fees from the
signal flickering BUY↔HOLD on a daily strategy. Implemented in
`app/models/evaluator.py::strategy_returns` (BUY enters, SELL exits, HOLD
carries the prior position forward; start flat until the first BUY/SELL), and
the executor (`app/trading/executor.py::decide`) follows the same rule, so
paper results are comparable with the backtest.

Long/flat only: no shorting, no leverage, no partial positions.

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
- **Position state** (are we holding? at what entry price?) is rebuilt from
  the `trades` table on every tick, never stored in the model.
- **Risk rules** read that state and can override the signal:
  - `STOP_LOSS_PCT`: exit when the price is that far below the average entry,
    whatever the signal says. Checked before the signal.
  - `MAX_POSITION_USD`: caps the size of a BUY. Without it, paper mode puts
    all paper cash in, like the backtest.

What exists is the minimum. The stop-loss is only checked once a day at the
daily close, so an intraday crash can go far past it before the bot reacts.
There's no daily loss limit, no drawdown kill switch and no volatility-based
sizing yet.

**Live trading refuses to run without both rules set**, and without Kraken
keys. `live_blockers()` lists what's missing and the dashboard shows it.

## Paper vs. live, pause vs. resume

Two separate switches, on purpose:

- **Paper or live** is the `LIVE_TRADING` env var on the server. Nothing in
  the API or dashboard can change it, so a leaked `API_SECRET` can't turn on
  real money.
- **Paused or running** is a row in `bot_state`, flipped from the dashboard
  with `API_SECRET`. The bot starts paused. While paused it still computes
  and stores the daily signal, it just doesn't trade.

`KRAKEN_VALIDATE_ONLY=true` is a step between the two: live mode, real keys,
but Kraken only validates each order without placing it.

## Safety rules in the executor

- **One trade per candle per mode.** Checked before trading, and enforced by
  a unique constraint on `trades (symbol, ts, paper)`, so a second backend
  instance (e.g. two overlapping during a deploy) can't record a second
  trade. Re-running the tick is always safe.
- **Live mode only sells what the bot bought.** It sells at most the BTC the
  `trades` table says it holds, capped at the real Kraken balance. Other BTC
  in the account is never touched.
- **Order sizes** are rounded down to 1e-8 BTC and skipped below Kraken's
  minimum (0.00005 BTC).

## Model memory

Two senses of "memory", opposite answers:

- **Market memory (use past prices to predict):** already handled. Features in
  `app/features/engineering.py` (`return_7d`, `sma_21`, `rsi_14`,
  `volatility_7d`, …) encode a fixed lookback window. No recurrent/sequence
  architecture needed now — daily BTC is data-starved (~5,500 candles ever) and
  LSTMs/transformers would overfit. "More memory" was added as longer-lookback
  features (`return_30d`, `sma_50`, `volatility_30d`, …) — same model, no new
  complexity. It didn't produce an edge either (see
  [future-directions.md](./future-directions.md)). Revisit sequence models
  only if we move to intraday data.
- **Position memory (does the bot remember what it owns):** yes — but that's the
  trading layer's job (the `trades` table + risk overlay above), not the model's.

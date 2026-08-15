# Future directions (parked, not scheduled)

Ideas surfaced during model work that are worth revisiting later but are
explicitly **not** next — see [CLAUDE.md](../CLAUDE.md) for the active plan
(sentiment analysis, step 6, is next).

## Volatility / options trading (parked until after sentiment)

**Idea:** instead of (or alongside) predicting BTC *direction*, predict BTC
*volatility* and trade that view via options/vol instruments, rather than
spot buy/sell.

**Why this looked promising:**
- Directional prediction (the current model) has repeatedly shown ~no edge
  across several honest tests — more features, finer walk-forward fold
  granularity, longer (3-day) horizon. See the `model-baseline-findings`
  history for details.
- Volatility clustering (GARCH-type effects) is one of the most robust,
  reproducible stylized facts in quantitative finance — much more robust than
  short-horizon directional predictability.
- Suggestive evidence already in this project's own data: `bb_width_20`
  (a volatility feature) was the single most important feature in *every*
  walk-forward fold of the direction model, even though direction itself
  didn't show a reliable edge. That points at volatility regime being more
  structured/forecastable than direction, at least for this feature set.

**Important nuance — this is not a free upgrade:**
Forecasting "vol will rise" isn't enough to profit on an options desk;
options are priced off *implied* vol, so the edge has to be a mismatch
between your realized-vol forecast and the market's already-priced-in
implied vol (e.g. Deribit's DVOL). That means the eventual ML target would be
something like "forecasted realized vol vs. current implied vol," which
needs an IV data source — comparable scope to the sentiment pipeline, not a
small add-on.

**Market landscape (checked 2026-08-05):**
- Deribit is the dominant venue — ~55% of BTC options volume, ~49% of the
  total crypto options market — and publishes **DVOL**, a native BTC/ETH
  implied-volatility index (crypto's rough equivalent of VIX), plus DVOL
  futures for trading vol directly without managing option Greeks.
- CME also lists BTC/ETH options (lower volume, more institutional/regulated).
- **Kraken** (our planned exchange) launched USD-settled, European-style
  BTC/ETH options on Kraken Pro in **July 2026**, integrated into the same
  portfolio-margin account as spot/futures — but access is currently
  **RFQ-only, gated to eligible professional/institutional clients**; retail
  and EU access is planned for later in 2026 but isn't open yet. Deribit is
  the practically-accessible venue today.

**Before committing any infra to this:** validate cheaply first using data
already on hand — reformulate a target as "will realized volatility over the
next N days be higher or lower than now" and run it through the existing
walk-forward harness (`scripts/evaluate.py` / `app/models/trainer.py`). No new
data source needed for that first check. Only invest in an IV data pipeline
(Deribit DVOL API) and options execution if that shows a real, robust edge —
the same standard we've held the direction model to.

**Decision (2026-08-05):** parked. Sentiment analysis (plan step 6) goes
first; revisit this after.

## Sentiment (plan step 6) — historical-depth limitation

**Data source:** CryptoPanic API (`app/data/sentiment.py`), scored with a
pretrained crypto-sentiment model (`ElKulako/cryptobert`), not an LLM or a
lexicon.

**Constraint discovered during implementation (2026-08-15):** CryptoPanic's
posts API is a rolling *current* feed with no historical date-range query
param — there is no way to backfill years of news the way `scripts/backfill.py`
backfills candles from CryptoCompare. `scripts/backfill_sentiment.py --start
2018-01-01` only retrieves whatever the live feed still exposes (realistically
days-to-weeks), never the multi-year archive the price-only baseline was
walk-forward validated across.

**Decision:** build the full pipeline (ingestion, DB table, feature merge,
training/inference wiring) now anyway and start the daily scheduler tick
immediately — every day of delay collecting is unrecoverable, since there's
no way to fill it in later. Any edge measurement from `scripts/evaluate.py`
until enough live history accrues (weeks/months) is **provisional**: a
short-window, single-regime sample, not a walk-forward-across-regimes result
like the price-only baseline in `model-baseline-findings`. Re-run the
`--no-sentiment` A/B comparison periodically as history builds up before
treating any verdict — positive or negative — as conclusive.

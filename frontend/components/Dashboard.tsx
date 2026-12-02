"use client";

import { useMemo, useState, type ReactNode } from "react";
import {
  tsToMs,
  type Backtest,
  type Candle,
  type Coverage,
  type ModelStatus,
  type Prediction,
  type SentimentRow,
  type TradingStatus,
} from "@/lib/api";
import { DAY_MS, axisUSD, fmtDate, fmtNum, fmtPct, fmtUSD } from "@/lib/format";
import { windowStats } from "@/lib/metrics";
import BotPanel, { ModeChip } from "./BotPanel";
import DataTable from "./DataTable";
import TimeChart from "./TimeChart";
import { useApi, type ApiState } from "./useApi";

type RangeKey = "90D" | "1Y" | "3Y" | "ALL" | "OOS";
const RANGES: { key: RangeKey; label: string; days?: number }[] = [
  { key: "90D", label: "90D", days: 90 },
  { key: "1Y", label: "1Y", days: 365 },
  { key: "3Y", label: "3Y", days: 365 * 3 },
  { key: "ALL", label: "All" },
  { key: "OOS", label: "Out-of-sample" },
];
const FEES = [0, 0.001, 0.0025, 0.004];

export default function Dashboard() {
  const [reloadKey, setReloadKey] = useState(0);
  // Captured once per page load: "how old is the data" doesn't need to tick.
  const [now] = useState(() => Date.now());
  const [range, setRange] = useState<RangeKey>("1Y");
  const [fee, setFee] = useState(0.0025);

  const health = useApi<{ status: string }>("/backend-health", reloadKey);
  const candles = useApi<{ candles: Candle[] }>("/api/v1/candles?limit=5000", reloadKey);
  const sentiment = useApi<{ sentiment: SentimentRow[] }>("/api/v1/sentiment?limit=5000", reloadKey);
  const coverage = useApi<Coverage>("/api/v1/sentiment/coverage", reloadKey);
  const prediction = useApi<Prediction>("/api/v1/predict", reloadKey);
  const model = useApi<ModelStatus>("/api/v1/model/status", reloadKey);
  const backtest = useApi<Backtest>(`/api/v1/backtest?fee=${fee}`, reloadKey);
  const [botKey, setBotKey] = useState(0);
  const trading = useApi<TradingStatus>("/api/v1/trading/status", reloadKey + botKey);

  const allCandles = useMemo(() => candles.data?.candles ?? [], [candles.data]);
  const oosMs = backtest.data?.oos_start ? tsToMs(backtest.data.oos_start) : null;
  const endMs = allCandles.length ? tsToMs(allCandles[allCandles.length - 1].ts) : now;
  const startMs = useMemo(() => {
    const r = RANGES.find((x) => x.key === range)!;
    if (r.key === "OOS") return oosMs ?? -Infinity;
    return r.days ? endMs - (r.days - 1) * DAY_MS : -Infinity;
  }, [range, endMs, oosMs]);

  const backendDown = health.error != null && !health.data;

  return (
    <main className="mx-auto max-w-6xl px-6 py-8 space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">CryptoSense · BTC/USD</h1>
          <p className="secondary text-sm mt-1">Daily model signal, trading bot, market data, sentiment, and backtest.</p>
        </div>
        <ModeChip state={trading} />
      </header>

      {backendDown && (
        <div className="card flex flex-wrap items-center justify-between gap-4" role="alert">
          <div>
            <p className="font-semibold">Can&apos;t reach the backend</p>
            <p className="secondary text-sm mt-1">
              Start it with <code>cd backend &amp;&amp; uvicorn app.main:app --reload</code> (expects it on{" "}
              <code>localhost:8000</code>; set <code>BACKEND_URL</code> otherwise). It also needs Postgres running.
            </p>
          </div>
          <button className="chip" onClick={() => setReloadKey((k) => k + 1)}>
            Retry
          </button>
        </div>
      )}

      <section className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        <SignalHero state={prediction} now={now} />
        <PriceTile state={candles} />
        <CoverageTile state={coverage} now={now} />
        <ModelTile state={model} />
      </section>

      <BotPanel state={trading} onChange={() => setBotKey((k) => k + 1)} />

      <section aria-label="Filters" className="flex flex-wrap items-center gap-4">
        <div className="seg" role="group" aria-label="Date range">
          {RANGES.map((r) => (
            <button
              key={r.key}
              aria-pressed={range === r.key}
              disabled={r.key === "OOS" && oosMs == null}
              title={r.key === "OOS" ? "From the model's training cutoff onward" : undefined}
              onClick={() => setRange(r.key)}
            >
              {r.label}
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2 text-[13px] secondary">
          Backtest fee per trade
          <select className="control" value={fee} onChange={(e) => setFee(Number(e.target.value))}>
            {FEES.map((f) => (
              <option key={f} value={f}>
                {fmtPct(f, 2)}
              </option>
            ))}
          </select>
        </label>
        <span className="text-[13px] muted">
          {Number.isFinite(startMs) ? fmtDate(Math.max(startMs, allCandles.length ? tsToMs(allCandles[0].ts) : startMs)) : "Start of history"} –{" "}
          {fmtDate(endMs)}
        </span>
      </section>

      <PriceSection state={candles} startMs={startMs} />
      <SentimentSection candles={allCandles} state={sentiment} startMs={startMs} />
      <BacktestSection state={backtest} startMs={startMs} />
    </main>
  );
}

/* ---------- shared bits ---------- */

function Card({ title, subtitle, children, dim }: { title: string; subtitle?: ReactNode; children: ReactNode; dim?: boolean }) {
  return (
    <section className="card" aria-label={title}>
      <h2 className="font-semibold">{title}</h2>
      {subtitle && <p className="secondary text-[13px] mt-1">{subtitle}</p>}
      <div className="mt-4 transition-opacity" style={{ opacity: dim ? 0.5 : 1 }}>
        {children}
      </div>
    </section>
  );
}

function Status({ kind, children }: { kind: "warning" | "critical" | "good"; children: ReactNode }) {
  const icon = kind === "good" ? "✓" : kind === "warning" ? "⚠" : "✕";
  return (
    <p className="flex items-start gap-2 text-[13px] secondary mt-2">
      <span aria-hidden style={{ color: `var(--status-${kind})` }}>
        {icon}
      </span>
      <span>
        <span className="sr-only">{kind}: </span>
        {children}
      </span>
    </p>
  );
}

function Unavailable<T>({ state, what }: { state: ApiState<T>; what: string }) {
  if (state.loading && !state.data) return <p className="muted text-[13px]">Loading…</p>;
  if (state.error && !state.data)
    return (
      <p className="muted text-[13px]">
        {what} unavailable{state.error.status ? `: ${state.error.message}` : ""}
      </p>
    );
  return null;
}

function Tile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="card">
      <p className="label">{label}</p>
      <div className="mt-2">{children}</div>
    </div>
  );
}

/* ---------- tiles ---------- */

const SIGNAL_ICON: Record<string, string> = { BUY: "▲", SELL: "▼", HOLD: "■" };
const SIGNAL_TEXT: Record<string, string> = {
  BUY: "Enter / stay long",
  SELL: "Exit to flat",
  HOLD: "Keep current position",
};

function SignalHero({ state, now }: { state: ApiState<Prediction>; now: number }) {
  const p = state.data;
  const daysOld = p ? Math.floor((now - tsToMs(p.as_of)) / DAY_MS) : 0;
  return (
    <Tile label="Today's model signal">
      {!p ? (
        <Unavailable state={state} what="Signal" />
      ) : (
        <>
          <p className="flex items-baseline gap-3">
            <span aria-hidden className="text-2xl secondary">
              {SIGNAL_ICON[p.signal]}
            </span>
            <span className="text-5xl font-semibold leading-none">{p.signal}</span>
          </p>
          <p className="secondary text-[13px] mt-2">
            {SIGNAL_TEXT[p.signal]} · {fmtPct(p.probability, 0)} model probability
          </p>
          <p className="muted text-[12px] mt-1">
            From the {fmtDate(tsToMs(p.as_of))} candle · model {p.model_version}
          </p>
          {daysOld > 1 && (
            <Status kind="warning">
              Latest candle is {daysOld} days old: the backend catches up on its next start.
            </Status>
          )}
          <p className="muted text-[12px] mt-2">
            Informational only. Walk-forward tests haven&apos;t shown a reliable edge yet.
          </p>
        </>
      )}
    </Tile>
  );
}

function PriceTile({ state }: { state: ApiState<{ candles: Candle[] }> }) {
  const c = state.data?.candles ?? [];
  const last = c[c.length - 1];
  const prev = c[c.length - 2];
  const delta = last && prev ? last.close / prev.close - 1 : null;
  return (
    <Tile label="BTC/USD close">
      {!last ? (
        <Unavailable state={state} what="Price" />
      ) : (
        <>
          <p className="text-3xl font-semibold">{fmtUSD(last.close)}</p>
          {delta != null && (
            <p className="text-[13px] mt-2" style={{ color: delta >= 0 ? "var(--delta-up)" : "var(--delta-down)" }}>
              <span aria-hidden>{delta >= 0 ? "▲" : "▼"} </span>
              {fmtPct(delta, 2, true)} <span className="secondary">vs prior day</span>
            </p>
          )}
          <p className="muted text-[12px] mt-1">Daily candle of {fmtDate(tsToMs(last.ts))} (UTC)</p>
        </>
      )}
    </Tile>
  );
}

function CoverageTile({ state, now }: { state: ApiState<Coverage>; now: number }) {
  const cov = state.data;
  if (!cov)
    return (
      <Tile label="Sentiment history">
        <Unavailable state={state} what="Coverage" />
      </Tile>
    );
  const target = tsToMs(cov.target_start);
  const total = Math.max(1, Math.round((now - target) / DAY_MS));
  const share = Math.min(1, cov.days / total);
  const missing = cov.gaps.reduce((a, g) => a + g.missing_days, 0);
  const newest = cov.gaps[0];
  return (
    <Tile label="Sentiment history">
      <p className="text-3xl font-semibold">{cov.days.toLocaleString()} days</p>
      <div
        className="mt-3 h-2 rounded-full overflow-hidden"
        style={{ background: "var(--meter-track)" }}
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(share * 100)}
        aria-label="Share of the target history backfilled"
      >
        <div className="h-full rounded-full" style={{ width: `max(${share * 100}%, 4px)`, background: "var(--series-1)" }} />
      </div>
      <p className="secondary text-[13px] mt-2">
        {fmtPct(share, 1)} of the way back to {fmtDate(target)}
      </p>
      {cov.first && cov.last && (
        <p className="muted text-[12px] mt-1">
          Stored: {fmtDate(tsToMs(cov.first))} – {fmtDate(tsToMs(cov.last))}
        </p>
      )}
      {newest ? (
        <Status kind="warning">
          {missing} missing days queued for gap-fill (newest: {fmtDate(tsToMs(newest.after) + DAY_MS, "short")} –{" "}
          {fmtDate(tsToMs(newest.before) - DAY_MS)}). Fills while the backend runs.
        </Status>
      ) : cov.days > 0 ? (
        <Status kind="good">No gaps in stored range</Status>
      ) : null}
    </Tile>
  );
}

function ModelTile({ state }: { state: ApiState<ModelStatus> }) {
  const m = state.data;
  return (
    <Tile label="Current model">
      {!m ? (
        <Unavailable state={state} what="Model" />
      ) : !m.current_version ? (
        <p className="secondary text-[13px]">No trained model. Run training first.</p>
      ) : (
        <>
          <p className="text-3xl font-semibold">{m.metrics.accuracy != null ? fmtPct(m.metrics.accuracy, 1) : "—"}</p>
          <p className="secondary text-[13px] mt-2">
            Hold-out accuracy{m.metrics.n ? ` on ${m.metrics.n.toLocaleString()} days` : ""} · 3 classes, so chance ≈ 33%
          </p>
          <p className="muted text-[12px] mt-1">
            {m.current_version} · {m.feature_columns.length} features
            {m.metrics.f1_macro != null ? ` · macro F1 ${fmtNum(m.metrics.f1_macro)}` : ""}
          </p>
        </>
      )}
    </Tile>
  );
}

/* ---------- charts ---------- */

function PriceSection({ state, startMs }: { state: ApiState<{ candles: Candle[] }>; startMs: number }) {
  const rows = useMemo(
    () => (state.data?.candles ?? []).filter((c) => tsToMs(c.ts) >= startMs),
    [state.data, startMs],
  );
  const dates = rows.map((c) => tsToMs(c.ts));
  const closes = rows.map((c) => c.close);
  const yFormat = axisUSD(Math.max(0, ...closes));
  return (
    <Card title="Price" subtitle="BTC/USD daily close (UTC)">
      {rows.length === 0 ? (
        <Unavailable state={state} what="Price history" />
      ) : (
        <>
          <TimeChart
            dates={dates}
            series={[{ key: "close", label: "Close", color: "var(--series-1)", values: closes }]}
            yFormat={yFormat}
            valueFormat={fmtUSD}
            area
            ariaLabel="BTC/USD daily close price"
          />
          <DataTable
            caption="BTC/USD daily candles"
            columns={["Date", "Open", "High", "Low", "Close"]}
            rows={rows.map((c) => [fmtDate(tsToMs(c.ts)), fmtUSD(c.open), fmtUSD(c.high), fmtUSD(c.low), fmtUSD(c.close)])}
          />
        </>
      )}
    </Card>
  );
}

function SentimentSection({
  candles,
  state,
  startMs,
}: {
  candles: Candle[];
  state: ApiState<{ sentiment: SentimentRow[] }>;
  startMs: number;
}) {
  const { dates, values, rows } = useMemo(() => {
    const byDay = new Map((state.data?.sentiment ?? []).map((s) => [tsToMs(s.ts), s]));
    const inRange = candles.map((c) => tsToMs(c.ts)).filter((t) => t >= startMs);
    return {
      dates: inRange,
      values: inRange.map((t) => byDay.get(t)?.score ?? null),
      rows: inRange.flatMap((t) => {
        const s = byDay.get(t);
        return s ? [[fmtDate(t), fmtNum(s.score, 3), s.sample_size]] : [];
      }),
    };
  }, [candles, state.data, startMs]);
  const covered = values.filter((v) => v != null).length;

  return (
    <Card
      title="News sentiment"
      subtitle={
        <>
          Daily mean of P(bullish) − P(bearish) per headline (CryptoBERT on CryptoCompare News). Above 0 leans bullish
          (blue), below leans bearish (red).
          {dates.length > 0 && ` Covers ${covered} of ${dates.length} days in this range.`}
        </>
      }
    >
      {dates.length === 0 || (!state.data && state.error) ? (
        <Unavailable state={state} what="Sentiment" />
      ) : covered === 0 ? (
        <p className="muted text-[13px]">
          No sentiment stored for this range yet. The scheduler backfills it over time.
        </p>
      ) : (
        <>
          <TimeChart
            dates={dates}
            kind="bars"
            symmetric
            refLine={0}
            height={200}
            series={[{ key: "score", label: "Sentiment", color: "var(--series-1)", values }]}
            negColor="var(--diverge-neg)"
            yFormat={(v) => fmtNum(v, 2)}
            valueFormat={(v) => fmtNum(v, 3)}
            nullLabel="No data yet"
            ariaLabel="Daily news sentiment score"
          />
          <DataTable caption="Daily sentiment" columns={["Date", "Score", "Headlines"]} rows={rows} />
        </>
      )}
    </Card>
  );
}

function BacktestSection({ state, startMs }: { state: ApiState<Backtest>; startMs: number }) {
  const bt = state.data;
  const view = useMemo(() => {
    if (!bt) return null;
    const first = bt.curve.findIndex((p) => tsToMs(p.ts) >= startMs);
    if (first < 0) return null;
    const points = bt.curve.slice(first);
    const prev = first > 0 ? bt.curve[first - 1] : undefined;
    const baseS = prev?.strategy ?? 1;
    const baseB = prev?.buy_hold ?? 1;
    const oos = bt.oos_start ? tsToMs(bt.oos_start) : null;
    return {
      points,
      dates: points.map((p) => tsToMs(p.ts)),
      strategy: points.map((p) => p.strategy / baseS),
      buyHold: points.map((p) => p.buy_hold / baseB),
      stats: windowStats(points, prev),
      oos,
      inSampleDays: oos == null ? points.length : points.filter((p) => tsToMs(p.ts) < oos).length,
    };
  }, [bt, startMs]);

  const mult = (v: number) => `${v.toFixed(2)}×`;

  return (
    <Card
      title="Backtest: model strategy vs. buy & hold"
      subtitle={
        bt
          ? `Growth of $1 from the start of the range, long/flat per the daily signal, ${fmtPct(bt.fee, 2)} fee per position change.`
          : undefined
      }
      dim={state.loading && !!bt}
    >
      {!bt || !view ? (
        <Unavailable state={state} what="Backtest" />
      ) : (
        <>
          {view.stats && (
            <dl className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-5">
              <Stat label="Strategy return" value={fmtPct(view.stats.strategyReturn, 1, true)} />
              <Stat label="Buy & hold return" value={fmtPct(view.stats.buyHoldReturn, 1, true)} />
              <Stat label="Max drawdown" value={fmtPct(view.stats.maxDrawdown, 1)} />
              <Stat label="Sharpe (annualized)" value={fmtNum(view.stats.sharpe)} />
              <Stat
                label="Trades · time long"
                value={`${view.stats.trades} · ${fmtPct(view.stats.exposure, 0)}`}
              />
            </dl>
          )}
          <TimeChart
            dates={view.dates}
            series={[
              { key: "strategy", label: "Model strategy", color: "var(--series-1)", values: view.strategy },
              { key: "bh", label: "Buy & hold", color: "var(--series-2)", values: view.buyHold },
            ]}
            refLine={1}
            yFormat={mult}
            valueFormat={mult}
            endLabels
            shade={
              view.oos != null
                ? { from: view.dates[0], to: view.oos, label: "In-sample: model trained on this" }
                : null
            }
            ariaLabel="Equity curve of the model strategy versus buy and hold"
          />
          {view.oos == null ? (
            <Status kind="warning">
              This model doesn&apos;t record its training cutoff, so in-sample and out-of-sample can&apos;t be told
              apart. Treat the whole curve as possibly in-sample. Retraining records the cutoff.
            </Status>
          ) : view.inSampleDays > 0 ? (
            <Status kind="warning">
              {view.inSampleDays} of {view.points.length} days in this range were in the training set, which flatters
              the strategy. Use &ldquo;Out-of-sample&rdquo; for honest numbers
              {bt.oos_start_estimated ? " (cutoff estimated from the training row count)" : ""}.
            </Status>
          ) : (
            <Status kind="good">
              Entire range is out-of-sample{bt.oos_start_estimated ? " (cutoff estimated from the training row count)" : ""}.
            </Status>
          )}
          <DataTable
            caption="Backtest equity curve"
            columns={["Date", "Position", "Strategy", "Buy & hold"]}
            rows={view.points.map((p, i) => [
              fmtDate(view.dates[i]),
              p.position ? "Long" : "Flat",
              mult(view.strategy[i]),
              mult(view.buyHold[i]),
            ])}
          />
        </>
      )}
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="label">{label}</dt>
      <dd className="text-xl font-semibold mt-1">{value}</dd>
    </div>
  );
}

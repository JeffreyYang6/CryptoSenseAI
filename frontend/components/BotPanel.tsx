"use client";

import { useState, type FormEvent } from "react";
import { ApiError, postJson, tsToMs, type TickResult, type TradingStatus } from "@/lib/api";
import { fmtDate, fmtPct, fmtUSD } from "@/lib/format";
import DataTable from "./DataTable";
import type { ApiState } from "./useApi";

const KEY_STORAGE = "cryptosense.apiKey";

function readKey(): string {
  try {
    return localStorage.getItem(KEY_STORAGE) ?? "";
  } catch {
    return "";
  }
}

function writeKey(v: string) {
  try {
    if (v) localStorage.setItem(KEY_STORAGE, v);
    else localStorage.removeItem(KEY_STORAGE);
  } catch {
    // Storage blocked: the key just won't be remembered.
  }
}

const TICK_KIND: Record<TickResult["status"], "good" | "warning" | "critical"> = {
  traded: "good",
  validated: "good",
  no_action: "good",
  paused: "warning",
  skipped: "warning",
  error: "critical",
};

/** Mode chip for the page header. */
export function ModeChip({ state }: { state: ApiState<TradingStatus> }) {
  const s = state.data;
  const [color, text, title] = !s
    ? ["var(--text-muted)", "Bot status unknown", "Couldn't load /trading/status"]
    : !s.enabled
      ? ["var(--text-muted)", `${s.mode === "live" ? "Live" : "Paper"} · paused`, "The bot is not trading"]
      : s.mode === "live"
        ? s.validate_only
          ? ["var(--status-warning)", "Live · validate-only", "Orders are checked by Kraken but not placed"]
          : ["var(--status-critical)", "Live trading · real money", "Orders are placed on Kraken"]
        : ["var(--status-good)", "Paper trading", "Simulated trades, no real money"];
  return (
    <span className="chip" title={title}>
      <svg width="8" height="8" aria-hidden>
        <circle cx="4" cy="4" r="4" style={{ fill: color }} />
      </svg>
      {text}
    </span>
  );
}

export default function BotPanel({ state, onChange }: { state: ApiState<TradingStatus>; onChange: () => void }) {
  const [apiKey, setApiKey] = useState(readKey);
  const [draftKey, setDraftKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runResult, setRunResult] = useState<TickResult | null>(null);

  const s = state.data;

  async function call(path: string, body: unknown) {
    setBusy(true);
    setError(null);
    try {
      const out = await postJson<unknown>(path, body, apiKey);
      onChange();
      return out;
    } catch (err) {
      const e = err as ApiError;
      if (e.status === 401) {
        writeKey("");
        setApiKey("");
      }
      setError(e.message);
      return null;
    } finally {
      setBusy(false);
    }
  }

  function saveKey(e: FormEvent) {
    e.preventDefault();
    writeKey(draftKey.trim());
    setApiKey(draftKey.trim());
    setDraftKey("");
  }

  if (!s)
    return (
      <section className="card" aria-label="Trading bot">
        <h2 className="font-semibold">Trading bot</h2>
        <p className="muted text-[13px] mt-2">
          {state.loading ? "Loading…" : `Bot status unavailable${state.error?.status ? `: ${state.error.message}` : ""}`}
        </p>
      </section>
    );

  const p = s.position;
  const live = s.mode === "live";
  const tick = runResult ?? s.last_tick;
  const blocked = live && s.live_blockers.length > 0;

  return (
    <section className="card" aria-label="Trading bot">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="font-semibold">Trading bot</h2>
          <p className="secondary text-[13px] mt-1">
            {live ? (
              s.validate_only ? (
                <>Live mode, validate-only: Kraken checks each order but nothing is placed.</>
              ) : (
                <>
                  <strong style={{ color: "var(--status-critical)" }}>Live: places real orders on Kraken.</strong> Only
                  trades BTC the bot bought itself.
                </>
              )
            ) : (
              <>Paper mode: simulated fills at the daily close, {fmtUSD(s.paper_starting_cash ?? 0)} starting cash.</>
            )}{" "}
            Runs daily at 00:05 UTC. Long/flat, same rule as the backtest.
          </p>
          <p className="muted text-[12px] mt-1">
            Max position {s.max_position_usd != null ? fmtUSD(s.max_position_usd) : "none (all cash)"} · stop-loss{" "}
            {s.stop_loss_pct != null ? fmtPct(s.stop_loss_pct, 1) : "off"} · paper ↔ live is set by{" "}
            <code>LIVE_TRADING</code> on the server
          </p>
        </div>
        {apiKey ? (
          <div className="flex items-center gap-2">
            <button
              className="chip"
              disabled={busy || (!s.enabled && blocked)}
              title={!s.enabled && blocked ? "Fix the live-mode blockers first" : undefined}
              onClick={() => call("/api/v1/trading/enabled", { enabled: !s.enabled })}
            >
              {s.enabled ? "Pause bot" : "Resume bot"}
            </button>
            <button
              className="chip"
              disabled={busy}
              title="Run today's decision now. Never trades twice on the same candle."
              onClick={async () => setRunResult((await call("/api/v1/trading/run", {})) as TickResult | null)}
            >
              Run now
            </button>
            <button
              className="chip"
              title="Forget the API key in this browser"
              onClick={() => {
                writeKey("");
                setApiKey("");
              }}
            >
              Lock
            </button>
          </div>
        ) : (
          <form className="flex items-center gap-2" onSubmit={saveKey}>
            <label className="sr-only" htmlFor="api-key">
              API key
            </label>
            <input
              id="api-key"
              type="password"
              autoComplete="off"
              placeholder="API_SECRET to control the bot"
              className="control text-[13px] px-2.5 py-1.5 rounded-lg"
              style={{ border: "1px solid var(--border)", background: "var(--surface-1)" }}
              value={draftKey}
              onChange={(e) => setDraftKey(e.target.value)}
            />
            <button className="chip" type="submit" disabled={!draftKey.trim()}>
              Unlock
            </button>
          </form>
        )}
      </div>

      {error && <Line kind="critical">{error}</Line>}
      {blocked && <Line kind="critical">Live trading blocked: {s.live_blockers.join("; ")}.</Line>}

      <dl className="grid grid-cols-2 md:grid-cols-5 gap-4 mt-5">
        <Stat label="Status" value={s.enabled ? "Running" : "Paused"} />
        <Stat label="Position" value={p.qty > 0 ? `${p.qty.toFixed(5)} BTC` : "Flat"} />
        <Stat label="Avg entry" value={p.avg_entry != null ? fmtUSD(p.avg_entry) : "—"} />
        <Stat label={live ? "Position value" : "Paper equity"} value={fmtOpt(live ? p.value : p.equity)} />
        <Stat
          label="P&L (all trades)"
          value={p.pnl != null ? `${p.pnl >= 0 ? "+" : ""}${fmtUSD(p.pnl).replace("-", "−")}` : "—"}
          color={p.pnl == null || p.pnl === 0 ? undefined : p.pnl > 0 ? "var(--delta-up)" : "var(--delta-down)"}
        />
      </dl>

      {tick ? (
        <Line kind={TICK_KIND[tick.status]}>
          Last run {fmtDate(tsToMs(tick.at))} {new Date(tsToMs(tick.at)).toISOString().slice(11, 16)} UTC:{" "}
          {tick.message}
        </Line>
      ) : (
        <p className="muted text-[12px] mt-3">No run since the backend started.</p>
      )}

      {s.trades.length === 0 ? (
        <p className="muted text-[13px] mt-3">No {s.mode} trades yet.</p>
      ) : (
        <DataTable
          caption={`${s.mode} trades`}
          columns={["Candle", "Side", "Qty (BTC)", "Price", "Fee", "Reason"]}
          rows={s.trades
            .slice()
            .reverse()
            .map((t) => [
              fmtDate(tsToMs(t.ts)),
              t.side,
              t.qty.toFixed(5),
              fmtUSD(t.price),
              fmtUSD(t.fee),
              t.reason === "stop_loss" ? "Stop-loss" : "Signal",
            ])}
        />
      )}
    </section>
  );
}

function fmtOpt(v: number | null) {
  return v != null ? fmtUSD(v) : "—";
}

function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div>
      <dt className="label">{label}</dt>
      <dd className="text-xl font-semibold mt-1 tabular" style={color ? { color } : undefined}>
        {value}
      </dd>
    </div>
  );
}

function Line({ kind, children }: { kind: "good" | "warning" | "critical"; children: React.ReactNode }) {
  const icon = kind === "good" ? "✓" : kind === "warning" ? "⚠" : "✕";
  return (
    <p className="flex items-start gap-2 text-[13px] secondary mt-3" role={kind === "critical" ? "alert" : undefined}>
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

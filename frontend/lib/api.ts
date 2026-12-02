// Typed client for the FastAPI backend. Requests go to this Next app and are
// proxied to FastAPI by the route handlers in app/api/v1 (see lib/backend.ts).

export type Candle = {
  ts: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type SentimentRow = { ts: string; score: number; sample_size: number };

export type Coverage = {
  symbol: string;
  target_start: string;
  first: string | null;
  last: string | null;
  days: number;
  gaps: { after: string; before: string; missing_days: number }[];
};

export type Signal = "BUY" | "SELL" | "HOLD";

export type Prediction = {
  symbol: string;
  signal: Signal;
  probability: number;
  model_version: string;
  as_of: string;
};

export type ModelStatus = {
  current_version: string | null;
  available_versions: string[];
  feature_columns: string[];
  metrics: Record<string, number>;
};

export type EquityPoint = {
  ts: string;
  position: number;
  strategy: number;
  buy_hold: number;
};

export type Backtest = {
  symbol: string;
  model_version: string;
  fee: number;
  metrics: Record<string, number>;
  oos_start: string | null;
  oos_start_estimated: boolean;
  curve: EquityPoint[];
};

export type TickResult = {
  at: string;
  mode: "paper" | "live";
  status: "traded" | "validated" | "no_action" | "paused" | "skipped" | "error";
  message: string;
  signal: Signal | null;
  probability: number | null;
  candle_ts: string | null;
};

export type BotTrade = {
  ts: string;
  created_at: string;
  side: "BUY" | "SELL";
  qty: number;
  price: number;
  fee: number;
  reason: string | null;
  order_id: string | null;
};

export type TradingStatus = {
  symbol: string;
  mode: "paper" | "live";
  enabled: boolean;
  live_blockers: string[];
  validate_only: boolean;
  max_position_usd: number | null;
  stop_loss_pct: number | null;
  paper_starting_cash: number | null;
  position: {
    qty: number;
    avg_entry: number | null;
    price: number | null;
    value: number | null;
    cash: number | null;
    equity: number | null;
    pnl: number | null;
  };
  trades: BotTrade[];
  last_tick: TickResult | null;
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function getJson<T>(path: string, signal?: AbortSignal, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { cache: "no-store", ...init, signal });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "Network error");
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // Non-JSON error body (e.g. the proxy couldn't reach FastAPI).
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export function postJson<T>(path: string, body: unknown, apiKey: string): Promise<T> {
  return getJson<T>(path, undefined, {
    method: "POST",
    headers: { "content-type": "application/json", "x-api-key": apiKey },
    body: JSON.stringify(body),
  });
}

/** Backend timestamps are naive UTC ("2026-11-06T00:00:00"). */
export function tsToMs(ts: string): number {
  return Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(ts) ? ts : `${ts}Z`);
}

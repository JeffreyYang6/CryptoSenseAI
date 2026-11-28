import type { EquityPoint } from "./api";

export type WindowStats = {
  strategyReturn: number;
  buyHoldReturn: number;
  maxDrawdown: number;
  sharpe: number;
  trades: number;
  exposure: number; // share of periods spent long
  days: number;
};

/**
 * Backtest stats for a slice of the backend's equity curve, so the numbers
 * always describe exactly the window the chart shows. Mirrors
 * app/models/evaluator.py::backtest (sqrt(365) Sharpe, sample std, a trade
 * per position change) but rebased to the window's start.
 *
 * `prev` is the curve point just before the window (undefined at the very
 * start of history), used as the rebasing anchor and prior position.
 */
export function windowStats(points: EquityPoint[], prev?: EquityPoint): WindowStats | null {
  if (points.length === 0) return null;
  let lastS = prev?.strategy ?? 1;
  let lastPos = prev?.position ?? 0;
  const baseS = lastS;
  const baseB = prev?.buy_hold ?? 1;

  const rets: number[] = [];
  let peak = 1;
  let maxDd = 0;
  let trades = 0;
  let long = 0;
  for (const p of points) {
    rets.push(p.strategy / lastS - 1);
    lastS = p.strategy;
    const eq = p.strategy / baseS;
    peak = Math.max(peak, eq);
    maxDd = Math.min(maxDd, eq / peak - 1);
    trades += Math.abs(p.position - lastPos);
    lastPos = p.position;
    long += p.position;
  }

  const mean = rets.reduce((a, b) => a + b, 0) / rets.length;
  const variance = rets.length > 1 ? rets.reduce((a, r) => a + (r - mean) ** 2, 0) / (rets.length - 1) : 0;
  const std = Math.sqrt(variance);
  const last = points[points.length - 1];

  return {
    strategyReturn: last.strategy / baseS - 1,
    buyHoldReturn: last.buy_hold / baseB - 1,
    maxDrawdown: maxDd,
    sharpe: std ? (Math.sqrt(365) * mean) / std : 0,
    trades: Math.round(trades),
    exposure: long / points.length,
    days: points.length,
  };
}

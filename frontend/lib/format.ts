export const DAY_MS = 86_400_000;

const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });

export function fmtUSD(v: number): string {
  return Math.abs(v) >= 1000 ? usd0.format(v) : usd2.format(v);
}

/** Axis ticks: in full under 10,000, compact on an axis that reaches it. */
export function axisUSD(maxAbs: number): (v: number) => string {
  if (maxAbs < 10_000) return (v) => usd0.format(v);
  return (v) =>
    v === 0
      ? "$0"
      : `$${new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(v)}`;
}

export function fmtPct(v: number, digits = 1, signed = false): string {
  const s = `${(v * 100).toFixed(digits)}%`;
  return signed && v > 0 ? `+${s}` : s.replace("-", "−");
}

export function fmtNum(v: number, digits = 2): string {
  return v.toFixed(digits).replace("-", "−");
}

export function fmtDate(ms: number, style: "short" | "long" | "month" | "year" = "long"): string {
  const d = new Date(ms);
  const opts: Intl.DateTimeFormatOptions =
    style === "year"
      ? { year: "numeric", timeZone: "UTC" }
      : style === "month"
        ? { month: "short", year: "numeric", timeZone: "UTC" }
        : style === "short"
          ? { month: "short", day: "numeric", timeZone: "UTC" }
          : { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" };
  return new Intl.DateTimeFormat("en-US", opts).format(d);
}

/** Round-number ticks spanning [min, max]; also returns the widened domain. */
export function niceTicks(min: number, max: number, count = 5): { ticks: number[]; lo: number; hi: number } {
  if (min === max) {
    const pad = Math.abs(min) * 0.05 || 1;
    min -= pad;
    max += pad;
  }
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const ticks: number[] = [];
  for (let v = lo; v <= hi + step * 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return { ticks, lo, hi };
}

/** Calendar-aligned x ticks (month/year boundaries, or day steps for short spans). */
export function dateTicks(t0: number, t1: number, maxTicks: number): { ticks: number[]; label: (ms: number) => string } {
  const spanDays = (t1 - t0) / DAY_MS;
  if (spanDays > 75) {
    for (const m of [1, 2, 3, 6, 12, 24, 48]) {
      if (spanDays / 30.44 / m <= maxTicks) {
        const start = new Date(t0);
        let y = start.getUTCFullYear();
        let mo = start.getUTCMonth() + 1; // first boundary strictly after t0's month start
        const ticks: number[] = [];
        for (;;) {
          if (mo > 11) {
            y += Math.floor(mo / 12);
            mo %= 12;
          }
          const ms = Date.UTC(y, mo, 1);
          if (ms > t1) break;
          if ((y * 12 + mo) % m === 0 && ms >= t0) ticks.push(ms);
          mo += 1;
        }
        return { ticks, label: (ms) => fmtDate(ms, m >= 12 ? "year" : "month") };
      }
    }
  }
  for (const step of [1, 2, 7, 14, 28]) {
    if (spanDays / step <= maxTicks) {
      const ticks: number[] = [];
      const first = Math.ceil(t0 / DAY_MS) * DAY_MS;
      for (let ms = first; ms <= t1; ms += step * DAY_MS) ticks.push(ms);
      return { ticks, label: (ms) => fmtDate(ms, "short") };
    }
  }
  return { ticks: [t0, t1], label: (ms) => fmtDate(ms, "short") };
}

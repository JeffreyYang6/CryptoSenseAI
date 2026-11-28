"use client";

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { DAY_MS, dateTicks, fmtDate, niceTicks } from "@/lib/format";

export type ChartSeries = {
  key: string;
  label: string;
  color: string; // CSS color / var(); marks only, never text
  values: (number | null)[];
};

type Props = {
  dates: number[]; // UTC ms, ascending, one per value
  series: ChartSeries[];
  kind?: "line" | "bars";
  height?: number; // total height, x-axis band included
  yFormat: (v: number) => string;
  valueFormat?: (v: number) => string;
  area?: boolean; // ~10% wash under a single line
  symmetric?: boolean; // y domain centred on 0 (diverging)
  negColor?: string; // bar color below 0 (diverging)
  refLine?: number; // solid baseline drawn at this value, kept in domain
  shade?: { from: number; to: number; label: string } | null;
  endLabels?: boolean;
  nullLabel?: string;
  ariaLabel: string;
};

const M_TOP = 14;
const M_BOTTOM = 28;
const M_LEFT = 60;

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

function nearestIndex(dates: number[], t: number): number {
  let lo = 0;
  let hi = dates.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (dates[mid] < t) lo = mid;
    else hi = mid;
  }
  return Math.abs(dates[lo] - t) <= Math.abs(dates[hi] - t) ? lo : hi;
}

function barPath(x: number, w: number, y0: number, y: number): string {
  const h = Math.abs(y0 - y);
  const r = Math.min(4, w / 2, h);
  if (y <= y0) {
    // grows up: rounded top, square at the baseline
    return `M${x},${y0}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y0}Z`;
  }
  return `M${x},${y0}V${y - r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y - r}V${y0}Z`;
}

export default function TimeChart({
  dates,
  series,
  kind = "line",
  height = 260,
  yFormat,
  valueFormat = yFormat,
  area = false,
  symmetric = false,
  negColor,
  refLine,
  shade,
  endLabels = false,
  nullLabel = "No data",
  ariaLabel,
}: Props) {
  const [ref, width] = useWidth();
  const [idx, setIdx] = useState<number | null>(null);
  const n = dates.length;
  const plotH = height - M_TOP - M_BOTTOM;

  // The y scale depends only on height, so it (and the end labels it places)
  // can be settled before the width-dependent x scale.
  const dom = useMemo(() => {
    const finite = series.flatMap((s) => s.values.filter((v): v is number => v != null && Number.isFinite(v)));
    if (refLine != null) finite.push(refLine);
    let { ticks, lo, hi } =
      finite.length === 0
        ? niceTicks(symmetric ? -1 : 0, 1, 4)
        : symmetric
          ? (() => {
              const m = Math.max(...finite.map(Math.abs)) || 1;
              return niceTicks(-m, m, 4);
            })()
          : niceTicks(Math.min(...finite), Math.max(...finite), 5);
    if (symmetric) {
      const m = Math.max(Math.abs(lo), Math.abs(hi));
      lo = -m;
      hi = m;
      ticks = ticks.filter((t) => t >= lo && t <= hi);
    }
    const y = (v: number) => M_TOP + (1 - (v - lo) / (hi - lo)) * plotH;
    return { ticks, y };
  }, [series, refLine, symmetric, plotH]);

  // Direct end labels (value + name, ~26px tall), skipped entirely when
  // they'd collide (never stacked); the legend + tooltip carry identity then.
  const ends = useMemo(() => {
    if (!endLabels) return [];
    const out = series.flatMap((s) => {
      for (let i = s.values.length - 1; i >= 0; i--) {
        const v = s.values[i];
        if (v != null) return [{ s, v, y: dom.y(v) }];
      }
      return [];
    });
    const ys = out.map((o) => o.y).sort((a, b) => a - b);
    return ys.some((y, i) => i > 0 && y - ys[i - 1] < 26) ? [] : out;
  }, [dom, series, endLabels]);

  const mRight = ends.length ? 96 : 12;
  const plotW = Math.max(0, width - M_LEFT - mRight);

  const geo = useMemo(() => {
    if (n === 0 || plotW <= 0) return null;
    const pad = kind === "bars" ? DAY_MS / 2 : 0;
    const t0 = dates[0] - pad;
    const t1 = dates[n - 1] + pad;
    const span = Math.max(t1 - t0, 1);
    const x = (t: number) => M_LEFT + ((t - t0) / span) * plotW;
    const xt = dateTicks(dates[0], dates[n - 1], Math.max(2, Math.floor(plotW / 96)));
    return { ticks: dom.ticks, y: dom.y, x, t0, span, xt };
  }, [dates, n, plotW, kind, dom]);

  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!geo) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    if (px < M_LEFT - 8 || px > M_LEFT + plotW + 8) return setIdx(null);
    const t = geo.t0 + ((px - M_LEFT) / plotW) * geo.span;
    setIdx(nearestIndex(dates, t));
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (n === 0) return;
    const step = e.shiftKey ? 10 : 1;
    const cur = idx ?? n - 1;
    const next =
      e.key === "ArrowLeft"
        ? cur - step
        : e.key === "ArrowRight"
          ? cur + step
          : e.key === "Home"
            ? 0
            : e.key === "End"
              ? n - 1
              : null;
    if (e.key === "Escape") return setIdx(null);
    if (next == null) return;
    e.preventDefault();
    setIdx(Math.max(0, Math.min(n - 1, next)));
  };


  const cx = geo && idx != null ? geo.x(dates[idx]) : null;
  const slot = plotW / Math.max(n, 1);
  const bw = slot >= 4 ? Math.min(24, slot - 2) : Math.max(slot, 0.75);

  return (
    <div>
      {series.length >= 2 && (
        <div className="flex flex-wrap gap-4 mb-2 text-[13px] secondary" aria-hidden>
          {series.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-2">
              <svg width="16" height="4">
                <line x1="0" y1="2" x2="16" y2="2" style={{ stroke: s.color }} strokeWidth="2" strokeLinecap="round" />
              </svg>
              {s.label}
            </span>
          ))}
        </div>
      )}
      <div
        ref={ref}
        className="relative chart-focus touch-none select-none"
        style={{ height }}
        tabIndex={0}
        role="group"
        aria-label={`${ariaLabel}. Use left and right arrow keys to read values.`}
        onPointerMove={onMove}
        onPointerLeave={() => setIdx(null)}
        onKeyDown={onKey}
        onFocus={() => setIdx((i) => i ?? n - 1)}
        onBlur={() => setIdx(null)}
      >
        {geo && (
          <svg width={width} height={height} className="block overflow-visible">
            {shade && shade.to > dates[0] && shade.from < dates[n - 1] && (
              <g>
                <rect
                  x={geo.x(Math.max(shade.from, dates[0]))}
                  y={M_TOP}
                  width={Math.max(0, geo.x(Math.min(shade.to, dates[n - 1])) - geo.x(Math.max(shade.from, dates[0])))}
                  height={plotH}
                  style={{ fill: "var(--shade)" }}
                />
                <text
                  x={geo.x(Math.max(shade.from, dates[0])) + 6}
                  y={M_TOP + 14}
                  fontSize="11"
                  style={{ fill: "var(--text-muted)" }}
                >
                  {shade.label}
                </text>
              </g>
            )}
            {geo.ticks.map((t) => (
              <g key={t}>
                <line x1={M_LEFT} x2={M_LEFT + plotW} y1={geo.y(t)} y2={geo.y(t)} style={{ stroke: "var(--grid)" }} />
                <text
                  x={M_LEFT - 8}
                  y={geo.y(t)}
                  dy="0.32em"
                  textAnchor="end"
                  fontSize="11"
                  className="tabular"
                  style={{ fill: "var(--text-muted)" }}
                >
                  {yFormat(t)}
                </text>
              </g>
            ))}
            {refLine != null && (
              <line
                x1={M_LEFT}
                x2={M_LEFT + plotW}
                y1={geo.y(refLine)}
                y2={geo.y(refLine)}
                style={{ stroke: "var(--axis)" }}
              />
            )}
            <line
              x1={M_LEFT}
              x2={M_LEFT + plotW}
              y1={M_TOP + plotH}
              y2={M_TOP + plotH}
              style={{ stroke: "var(--axis)" }}
            />
            {geo.xt.ticks.map((t) => (
              <text
                key={t}
                x={geo.x(t)}
                y={M_TOP + plotH + 18}
                textAnchor="middle"
                fontSize="11"
                style={{ fill: "var(--text-muted)" }}
              >
                {geo.xt.label(t)}
              </text>
            ))}

            {kind === "bars" &&
              series.map((s) => {
                const y0 = geo.y(0);
                return (
                  <g key={s.key}>
                    {s.values.map((v, i) =>
                      v == null ? null : (
                        <path
                          key={i}
                          d={barPath(geo.x(dates[i]) - bw / 2, bw, y0, geo.y(v))}
                          style={{
                            fill: v < 0 && negColor ? negColor : s.color,
                            opacity: idx == null || idx === i ? 1 : 0.55,
                          }}
                        />
                      ),
                    )}
                  </g>
                );
              })}

            {kind === "line" &&
              series.map((s) => {
                let d = "";
                let pen = false;
                s.values.forEach((v, i) => {
                  if (v == null) {
                    pen = false;
                    return;
                  }
                  d += `${pen ? "L" : "M"}${geo.x(dates[i]).toFixed(1)},${geo.y(v).toFixed(1)}`;
                  pen = true;
                });
                const bottom = M_TOP + plotH;
                return (
                  <g key={s.key}>
                    {area && series.length === 1 && d && (
                      <path
                        d={`${d}L${geo.x(dates[n - 1])},${bottom}L${geo.x(dates[0])},${bottom}Z`}
                        style={{ fill: s.color, opacity: 0.1 }}
                      />
                    )}
                    <path
                      d={d}
                      fill="none"
                      style={{ stroke: s.color }}
                      strokeWidth="2"
                      strokeLinejoin="round"
                      strokeLinecap="round"
                    />
                  </g>
                );
              })}

            {ends.map(({ s, v, y }) => (
              <g key={s.key}>
                <circle cx={M_LEFT + plotW} cy={y} r="4" style={{ fill: s.color, stroke: "var(--surface-1)" }} strokeWidth="2" />
                <text x={M_LEFT + plotW + 10} y={y - 2} fontSize="12" fontWeight="600" style={{ fill: "var(--text-primary)" }}>
                  {valueFormat(v)}
                </text>
                <text x={M_LEFT + plotW + 10} y={y + 12} fontSize="11" style={{ fill: "var(--text-secondary)" }}>
                  {s.label}
                </text>
              </g>
            ))}

            {cx != null && idx != null && (
              <g pointerEvents="none">
                <line x1={cx} x2={cx} y1={M_TOP} y2={M_TOP + plotH} style={{ stroke: "var(--text-muted)" }} />
                {kind === "line" &&
                  series.map((s) => {
                    const v = s.values[idx];
                    return v == null ? null : (
                      <circle
                        key={s.key}
                        cx={cx}
                        cy={geo.y(v)}
                        r="4"
                        style={{ fill: s.color, stroke: "var(--surface-1)" }}
                        strokeWidth="2"
                      />
                    );
                  })}
              </g>
            )}
          </svg>
        )}

        {cx != null && idx != null && (
          <div
            className="tooltip"
            aria-live="polite"
            style={cx > width * 0.6 ? { right: width - cx + 12 } : { left: cx + 12 }}
          >
            <div className="muted mb-1">{fmtDate(dates[idx])}</div>
            {series.map((s) => {
              const v = s.values[idx];
              const key = kind === "bars" && v != null && v < 0 && negColor ? negColor : s.color;
              return (
                <div key={s.key} className="flex items-center gap-2">
                  <svg width="12" height="4" aria-hidden>
                    <line x1="0" y1="2" x2="12" y2="2" style={{ stroke: key }} strokeWidth="2" strokeLinecap="round" />
                  </svg>
                  <strong className="tabular" style={{ color: "var(--text-primary)" }}>
                    {v == null ? nullLabel : valueFormat(v)}
                  </strong>
                  <span className="secondary">{s.label}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

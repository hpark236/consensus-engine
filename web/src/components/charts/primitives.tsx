import { useEffect, useRef, useState, type ReactNode } from "react";

/** Width of a container, tracked with ResizeObserver. */
export function useWidth<T extends HTMLElement>(fallback = 320) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.floor(entry.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

export const scale = (d0: number, d1: number, r0: number, r1: number) => (v: number) =>
  d1 === d0 ? (r0 + r1) / 2 : r0 + ((v - d0) / (d1 - d0)) * (r1 - r0);

export function linePath(points: [number, number][]) {
  return points.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
}

export interface Pad {
  t: number;
  r: number;
  b: number;
  l: number;
}

/** Probability y-axis with hairline gridlines (solid, recessive). */
export function YGrid({ y, width, pad, ticks = [0, 0.25, 0.5, 0.75, 1], fmt = (v: number) => `${Math.round(v * 100)}%` }: { y: (v: number) => number; width: number; pad: Pad; ticks?: number[]; fmt?: (v: number) => string }) {
  return (
    <g>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--color-grid)" strokeWidth={1} />
          <text x={pad.l - 8} y={y(t)} dy="0.32em" textAnchor="end" className="tnum" fontSize={11} fill="var(--color-muted)">
            {fmt(t)}
          </text>
        </g>
      ))}
    </g>
  );
}

export function Tooltip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  const left = x > width - 220 ? x - 196 : x + 14;
  return (
    <div
      className="pointer-events-none absolute z-20 min-w-[168px] rounded-lg border border-line bg-surface-2/95 px-3 py-2 text-xs shadow-xl backdrop-blur"
      style={{ left, top: Math.max(0, y - 12) }}
      role="status"
    >
      {children}
    </div>
  );
}

/** Tooltip row: value leads, label follows, keyed by a short stroke of the series color. */
export function TipRow({ color, value, label, ring = false }: { color: string; value: string; label: string; ring?: boolean }) {
  return (
    <div className="flex items-center gap-2 py-0.5">
      {ring ? (
        <span className="inline-block h-2.5 w-2.5 rounded-full border-2" style={{ borderColor: color }} />
      ) : (
        <span className="inline-block h-[2px] w-3 rounded" style={{ background: color }} />
      )}
      <span className="tnum font-semibold text-ink">{value}</span>
      <span className="text-ink-2">{label}</span>
    </div>
  );
}

export interface LegendItem {
  label: string;
  color: string;
  kind?: "line" | "rect" | "dot" | "ring" | "band";
}

export function Legend({ items }: { items: LegendItem[] }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-2">
      {items.map((it) => (
        <span key={it.label} className="inline-flex items-center gap-1.5">
          {it.kind === "rect" || it.kind === "band" ? (
            <span className="inline-block h-2.5 w-3 rounded-sm" style={{ background: it.color, opacity: it.kind === "band" ? 0.45 : 1 }} />
          ) : it.kind === "dot" ? (
            <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: it.color }} />
          ) : it.kind === "ring" ? (
            <span className="inline-block h-2.5 w-2.5 rounded-full border-2" style={{ borderColor: it.color }} />
          ) : (
            <span className="inline-block h-[2px] w-4 rounded" style={{ background: it.color }} />
          )}
          {it.label}
        </span>
      ))}
    </div>
  );
}

/** Every chart has a table twin so no value is gated behind hover. */
export function TableView({ head, rows, caption }: { head: string[]; rows: (string | number)[][]; caption?: string }) {
  return (
    <details className="group mt-3 text-xs text-ink-2">
      <summary className="cursor-pointer select-none text-muted hover:text-ink-2">View as table{caption ? ` (${caption})` : ""}</summary>
      <div className="mt-2 max-h-72 overflow-auto rounded-lg border border-line">
        <table className="w-full border-collapse">
          <thead className="sticky top-0 bg-surface-2">
            <tr>
              {head.map((h) => (
                <th key={h} className="px-3 py-1.5 text-left font-medium text-muted">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-t border-line">
                {r.map((c, j) => (
                  <td key={j} className="tnum px-3 py-1 text-ink-2">
                    {c}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export interface EdgeLabel {
  y: number;
  text: string;
  color?: string;
  bold?: boolean;
}

/** Right-margin labels pushed apart so none overlap (min gap in px), kept inside [top, bottom]. */
export function EdgeLabels({ labels, x, top, bottom, gap = 14 }: { labels: EdgeLabel[]; x: number; top: number; bottom: number; gap?: number }) {
  const sorted = [...labels].sort((a, b) => a.y - b.y).map((l) => ({ ...l, ly: l.y }));
  for (let i = 1; i < sorted.length; i++) sorted[i].ly = Math.max(sorted[i].ly, sorted[i - 1].ly + gap);
  const overflow = sorted.length ? sorted[sorted.length - 1].ly - bottom : 0;
  if (overflow > 0) sorted.forEach((l) => (l.ly -= overflow));
  for (let i = sorted.length - 2; i >= 0; i--) sorted[i].ly = Math.min(sorted[i].ly, sorted[i + 1].ly - gap);
  sorted.forEach((l) => (l.ly = Math.max(l.ly, top)));
  return (
    <g>
      {sorted.map((l) => (
        <g key={l.text}>
          {Math.abs(l.ly - l.y) > 2 && <line x1={x - 6} x2={x - 1} y1={l.y} y2={l.ly} stroke="var(--color-axis)" />}
          <text x={x} y={l.ly} dy="0.32em" fontSize={11} fontWeight={l.bold ? 600 : 400} fill={l.color ?? "var(--color-ink-2)"} className="tnum">
            {l.text}
          </text>
        </g>
      ))}
    </g>
  );
}

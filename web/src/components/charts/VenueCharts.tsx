import { useState } from "react";
import { pct } from "../../lib/format";
import { Legend, TipRow, Tooltip, linePath, scale, useWidth } from "./primitives";

export const VENUE_COLOR = { polymarket: "var(--color-poly)", kalshi: "var(--color-kalshi)" } as const;

export interface DotRow {
  key: string;
  label: string;
  sublabel: string;
  engine: number;
  blind: number | null;
  venues: { source: "polymarket" | "kalshi"; p: number | null }[];
}

/** One probability axis per row: engine, venues and blind average as dots, direct-labelled. */
export function DotPlot({ rows }: { rows: DotRow[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ row: number; label: string; value: number; color: string; ring?: boolean } | null>(null);
  const rowH = 78;
  const padL = 12;
  const padR = 16;
  const height = rows.length * rowH + 24;
  const x = scale(0, 1, padL, width - padR);

  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block" role="img" aria-label="Engine versus public market probabilities">
          {[0, 0.25, 0.5, 0.75, 1].map((t) => (
            <g key={t}>
              <line x1={x(t)} x2={x(t)} y1={0} y2={height - 24} stroke="var(--color-grid)" />
              <text x={x(t)} y={height - 8} textAnchor={t === 0 ? "start" : t === 1 ? "end" : "middle"} fontSize={11} fill="var(--color-muted)">
                {Math.round(t * 100)}%
              </text>
            </g>
          ))}
          {rows.map((r, i) => {
            const cy = i * rowH + 48;
            const marks = [
              { label: "Engine", value: r.engine, color: "var(--color-engine)" },
              ...r.venues.filter((v) => v.p != null).map((v) => ({ label: v.source === "polymarket" ? "Polymarket" : "Kalshi", value: v.p as number, color: VENUE_COLOR[v.source] })),
            ];
            const xs = marks.map((m) => x(m.value));
            // dots within 10px of each other form a cluster; spread each cluster vertically
            const order = marks.map((_, j) => j).sort((p, q) => xs[p] - xs[q]);
            const dy = new Array(marks.length).fill(0);
            let cluster: number[] = [];
            const flush = () => cluster.forEach((j, k) => (dy[j] = (k - (cluster.length - 1) / 2) * 12));
            order.forEach((j) => {
              if (cluster.length && xs[j] - xs[cluster[cluster.length - 1]] >= 10) {
                flush();
                cluster = [];
              }
              cluster.push(j);
            });
            flush();
            return (
              <g key={r.key}>
                <text x={padL} y={cy - 32} fontSize={12} fill="var(--color-ink)">
                  {r.label}
                  <tspan fill="var(--color-muted)"> {r.sublabel}</tspan>
                </text>
                <line x1={Math.min(...xs)} x2={Math.max(...xs)} y1={cy} y2={cy} stroke="var(--color-axis)" strokeWidth={2} />
                {r.blind != null && (
                  <circle cx={x(r.blind)} cy={cy} r={6} fill="var(--color-surface)" stroke="var(--color-ink-2)" strokeWidth={2} onPointerEnter={() => setHover({ row: i, label: "Blind average", value: r.blind as number, color: "var(--color-ink-2)", ring: true })} onPointerLeave={() => setHover(null)} />
                )}
                {marks.map((m, j) => (
                  <g key={m.label} onPointerEnter={() => setHover({ row: i, ...m })} onPointerLeave={() => setHover(null)}>
                    <circle cx={x(m.value)} cy={cy + dy[j]} r={12} fill="transparent" />
                    <circle cx={x(m.value)} cy={cy + dy[j]} r={6} fill={m.color} stroke="var(--color-surface)" strokeWidth={2} />
                    <text x={x(m.value)} y={cy + (j % 2 ? -16 : 24)} textAnchor="middle" fontSize={11} fill="var(--color-ink-2)" className="tnum">
                      {pct(m.value, 0)}
                    </text>
                  </g>
                ))}
              </g>
            );
          })}
        </svg>
        {hover && (
          <Tooltip x={x(hover.value)} y={hover.row * rowH + 10} width={width}>
            <TipRow color={hover.color} value={pct(hover.value, 1)} label={hover.label} ring={hover.ring} />
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend
          items={[
            { label: "Engine market price", color: "var(--color-engine)", kind: "dot" },
            { label: "Polymarket", color: "var(--color-poly)", kind: "dot" },
            { label: "Kalshi", color: "var(--color-kalshi)", kind: "dot" },
            { label: "Blind average", color: "var(--color-ink-2)", kind: "ring" },
          ]}
        />
      </div>
    </div>
  );
}

export function Sparkline({ values, color, width = 120, height = 28 }: { values: number[]; color: string; width?: number; height?: number }) {
  if (values.length === 0) return <span className="text-xs text-muted">no quotes</span>;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const x = scale(0, Math.max(values.length - 1, 1), 2, width - 4);
  const y = scale(lo - 0.01, hi + 0.01, height - 3, 3);
  const pts = values.map((v, i) => [x(i), y(v)] as [number, number]);
  return (
    <svg width={width} height={height} aria-hidden="true">
      {pts.length > 1 && <path d={linePath(pts)} fill="none" stroke={color} strokeWidth={1.5} />}
      <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r={2.5} fill={color} />
    </svg>
  );
}

/** Reliability diagram (forecast bucket vs observed frequency) for sample/filler data. */
export function Reliability({ series }: { series: { label: string; color: string; points: { p: number; freq: number; n: number }[] }[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const size = Math.min(width, 380);
  const pad = 36;
  const s = scale(0, 1, pad, size - 12);
  const sy = scale(0, 1, size - pad + 12, 12);
  return (
    <div ref={ref}>
      <svg width={size} height={size} className="block" role="img" aria-label="Calibration reliability diagram (sample data)">
        {[0, 0.5, 1].map((t) => (
          <g key={t}>
            <line x1={s(t)} x2={s(t)} y1={sy(0)} y2={sy(1)} stroke="var(--color-grid)" />
            <line x1={s(0)} x2={s(1)} y1={sy(t)} y2={sy(t)} stroke="var(--color-grid)" />
            <text x={s(t)} y={size - 8} textAnchor="middle" fontSize={11} fill="var(--color-muted)">
              {Math.round(t * 100)}%
            </text>
            <text x={pad - 6} y={sy(t)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--color-muted)">
              {Math.round(t * 100)}%
            </text>
          </g>
        ))}
        <line x1={s(0)} y1={sy(0)} x2={s(1)} y2={sy(1)} stroke="var(--color-ink-2)" strokeWidth={1} opacity={0.6} />
        {series.map((se) => (
          <g key={se.label}>
            <path d={linePath(se.points.map((p) => [s(p.p), sy(p.freq)]))} fill="none" stroke={se.color} strokeWidth={2} />
            {se.points.map((p, i) => (
              <circle key={i} cx={s(p.p)} cy={sy(p.freq)} r={3 + Math.sqrt(p.n)} fill={se.color} stroke="var(--color-surface)" strokeWidth={2} />
            ))}
          </g>
        ))}
      </svg>
      <div className="mt-2">
        <Legend items={[...series.map((se) => ({ label: se.label, color: se.color, kind: "dot" as const })), { label: "Perfect calibration", color: "var(--color-ink-2)" }]} />
      </div>
    </div>
  );
}

import { useState } from "react";
import type { MCResult } from "../../lib/montecarlo";
import { pct } from "../../lib/format";
import { EdgeLabels, Legend, TableView, TipRow, Tooltip, YGrid, linePath, scale, useWidth, type Pad } from "./primitives";

/** Percentile fan of the market price across all trials, per agent turn. */
export function FanChart({ result, trueP, agents }: { result: MCResult; trueP: number; agents: number }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const height = 320;
  const pad: Pad = { t: 16, r: 92, b: 34, l: 44 };
  const n = result.steps;
  const x = scale(0, Math.max(n, 1), pad.l, width - pad.r);
  const y = scale(0, 1, height - pad.b, pad.t);
  const band = (lo: "p5" | "p25", hi: "p95" | "p75") => {
    const top = result.bands.map((b, i) => [x(i), y(b[hi])] as [number, number]);
    const bot = result.bands.map((b, i) => [x(i), y(b[lo])] as [number, number]).reverse();
    return `${linePath(top)}L${bot.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join("L")}Z`;
  };
  const rounds = Math.round(n / Math.max(agents, 1));
  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    setHover(Math.max(0, Math.min(n, Math.round(((e.clientX - r.left) / r.width) * n))));
  };
  const hb = hover != null ? result.bands[hover] : null;

  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block" role="img" aria-label="Monte Carlo price fan">
          <YGrid y={y} width={width} pad={pad} />
          {Array.from({ length: rounds - 1 }, (_, i) => (i + 1) * agents).map((s) => (
            <line key={s} x1={x(s)} x2={x(s)} y1={pad.t} y2={height - pad.b} stroke="var(--color-axis)" />
          ))}
          {Array.from({ length: rounds }, (_, i) => (
            <text key={i} x={x(i * agents) + 6} y={height - pad.b + 16} fontSize={11} fill="var(--color-muted)">
              Round {i + 1}
            </text>
          ))}
          {result.samplePaths.map((p, i) => (
            <path key={i} d={linePath(p.map((v, j) => [x(j), y(v)]))} fill="none" stroke="var(--color-engine)" strokeOpacity={0.12} strokeWidth={1} />
          ))}
          <path d={band("p5", "p95")} fill="var(--color-engine)" opacity={0.14} />
          <path d={band("p25", "p75")} fill="var(--color-engine)" opacity={0.28} />
          <path d={linePath(result.bands.map((b, i) => [x(i), y(b.p50)]))} fill="none" stroke="var(--color-engine)" strokeWidth={2} />
          <line x1={pad.l} x2={width - pad.r} y1={y(trueP)} y2={y(trueP)} stroke="var(--color-ink)" strokeWidth={1.5} />
          <EdgeLabels
            x={width - pad.r + 8}
            top={pad.t}
            bottom={height - pad.b}
            labels={[
              { y: y(trueP), text: `true ${pct(trueP, 0)}`, color: "var(--color-ink)" },
              { y: y(result.bands[n].p50), text: `median ${pct(result.bands[n].p50, 0)}`, bold: true },
            ]}
          />
          {hover != null && hb && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={height - pad.b} stroke="var(--color-ink-2)" opacity={0.6} />
              <circle cx={x(hover)} cy={y(hb.p50)} r={4} fill="var(--color-engine)" stroke="var(--color-surface)" strokeWidth={2} />
            </g>
          )}
          <rect x={pad.l} y={pad.t} width={Math.max(0, width - pad.l - pad.r)} height={height - pad.t - pad.b} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
        </svg>
        {hover != null && hb && (
          <Tooltip x={x(hover)} y={y(hb.p75)} width={width}>
            <div className="mb-1 text-muted">Agent turn {hover}</div>
            <TipRow color="var(--color-engine)" value={pct(hb.p50)} label="median price" />
            <TipRow color="var(--color-engine)" value={`${pct(hb.p25, 0)} to ${pct(hb.p75, 0)}`} label="middle 50%" />
            <TipRow color="var(--color-engine)" value={`${pct(hb.p5, 0)} to ${pct(hb.p95, 0)}`} label="middle 90%" />
            <TipRow color="var(--color-ink)" value={pct(trueP, 0)} label="true probability" />
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend
          items={[
            { label: "Median market price", color: "var(--color-engine)" },
            { label: "Middle 50% of trials", color: "var(--color-engine)", kind: "band" },
            { label: "Middle 90% of trials", color: "rgba(57,135,229,0.4)", kind: "band" },
            { label: "True probability", color: "var(--color-ink)" },
          ]}
        />
      </div>
      <TableView
        caption="every 5th turn"
        head={["turn", "p5", "p25", "median", "p75", "p95"]}
        rows={result.bands.filter((_, i) => i % 5 === 0 || i === n).map((b) => [result.bands.indexOf(b), b.p5.toFixed(3), b.p25.toFixed(3), b.p50.toFixed(3), b.p75.toFixed(3), b.p95.toFixed(3)])}
      />
    </div>
  );
}

/** Where each trial ended: market price vs blind average, against the true probability. */
export function OutcomeDistribution({ result, trueP }: { result: MCResult; trueP: number }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const bins = 40;
  const count = (vals: number[]) => {
    const c = new Array(bins).fill(0);
    vals.forEach((v) => (c[Math.min(bins - 1, Math.floor(v * bins))] += 1));
    return c;
  };
  const market = count(result.finalPrices);
  const blind = count(result.blindAverages);
  const max = Math.max(1, ...market, ...blind);
  const height = 220;
  const pad: Pad = { t: 12, r: 12, b: 28, l: 36 };
  const bw = (width - pad.l - pad.r) / bins;
  const y = scale(0, max, height - pad.b, pad.t);
  const xv = (v: number) => pad.l + v * bins * bw;
  const curve = (c: number[]) => linePath(c.map((v, i) => [pad.l + (i + 0.5) * bw, y(v)]));

  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block" role="img" aria-label="Distribution of final prices">
          {[0, max].map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--color-grid)" />
              <text x={pad.l - 6} y={y(t)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--color-muted)" className="tnum">
                {t}
              </text>
            </g>
          ))}
          {market.map((c, i) =>
            c > 0 ? <rect key={i} x={pad.l + i * bw + 1} y={y(c)} width={Math.max(1, bw - 2)} height={y(0) - y(c)} rx={2} fill="var(--color-engine)" opacity={hover === i ? 1 : 0.85} /> : null,
          )}
          <path d={curve(blind)} fill="none" stroke="var(--color-ink-2)" strokeWidth={2} />
          <line x1={xv(trueP)} x2={xv(trueP)} y1={pad.t} y2={height - pad.b} stroke="var(--color-ink)" strokeWidth={1.5} />
          <text x={xv(trueP) + 5} y={pad.t + 10} fontSize={11} fill="var(--color-ink)">
            true {pct(trueP, 0)}
          </text>
          {[0, 0.25, 0.5, 0.75, 1].map((t) => (
            <text key={t} x={xv(t)} y={height - 8} textAnchor={t === 0 ? "start" : t === 1 ? "end" : "middle"} fontSize={11} fill="var(--color-muted)">
              {Math.round(t * 100)}%
            </text>
          ))}
          {market.map((_, i) => (
            <rect key={`h${i}`} x={pad.l + i * bw} y={pad.t} width={bw} height={height - pad.t - pad.b} fill="transparent" onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)} />
          ))}
        </svg>
        {hover != null && (
          <Tooltip x={pad.l + (hover + 0.5) * bw} y={40} width={width}>
            <div className="mb-1 text-muted">
              {pct(hover / bins, 1)} to {pct((hover + 1) / bins, 1)}
            </div>
            <TipRow color="var(--color-engine)" value={`${market[hover]} trials`} label="final market price" />
            <TipRow color="var(--color-ink-2)" value={`${blind[hover]} trials`} label="blind average" />
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend items={[{ label: "Final market price", color: "var(--color-engine)", kind: "rect" }, { label: "Blind average of agents", color: "var(--color-ink-2)" }, { label: "True probability", color: "var(--color-ink)" }]} />
      </div>
    </div>
  );
}

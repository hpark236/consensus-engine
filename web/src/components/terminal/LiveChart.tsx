import { useState } from "react";
import { pct, shortModel } from "../../lib/format";
import type { TerminalState } from "../../lib/runstate";
import { EdgeLabels, Legend, TipRow, Tooltip, YGrid, linePath, scale, useWidth, type Pad } from "../charts/primitives";
import { VENUE_COLOR } from "../charts/VenueCharts";

/** LMSR price after every trade of the run on screen, growing as trades stream in. */
export function LiveChart({ s, blind, height = 280 }: { s: TerminalState; blind: number | null; height?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>(640);
  const [hover, setHover] = useState<number | null>(null);
  const pad: Pad = { t: 14, r: 120, b: 28, l: 42 };
  const path = s.pricePath.length ? s.pricePath : [0.5];
  const expected = Math.max(path.length - 1, 1);
  const n = s.status === "running" ? Math.max(expected + 8, 20) : expected;
  const x = scale(0, n, pad.l, width - pad.r);
  const y = scale(0, 1, height - pad.b, pad.t);
  const pts = path.map((p, i) => [x(i), y(p)] as [number, number]);
  const area = pts.length > 1 ? `${linePath(pts)}L${pts[pts.length - 1][0]},${y(0)}L${pts[0][0]},${y(0)}Z` : "";
  const boundaries: { round: number; index: number }[] = [];
  s.pathRounds.forEach((r, i) => {
    if (i > 0 && r !== s.pathRounds[i - 1]) boundaries.push({ round: r, index: i - 1 });
  });
  const refs = s.external
    .filter((q) => q.probability != null)
    .map((q) => ({ label: q.source === "polymarket" ? "Polymarket" : "Kalshi", value: q.probability as number, color: VENUE_COLOR[q.source] }));
  const trades = s.log.filter((e) => e.type === "trade");
  const trade = hover != null && hover > 0 ? trades[hover - 1] : null;

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - rect.left) / rect.width) * n);
    setHover(Math.max(0, Math.min(path.length - 1, i)));
  };

  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block overflow-visible" role="img" aria-label="Market price after each trade">
          <defs>
            <linearGradient id="live-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="var(--color-engine)" stopOpacity={0.3} />
              <stop offset="100%" stopColor="var(--color-engine)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <YGrid y={y} width={width} pad={pad} />
          {boundaries.map((b) => (
            <g key={b.round}>
              <line x1={x(b.index)} x2={x(b.index)} y1={pad.t} y2={height - pad.b} stroke="var(--color-axis)" />
              <text x={x(b.index) + 5} y={height - pad.b + 16} fontSize={11} fill="var(--color-muted)">
                R{b.round}
              </text>
            </g>
          ))}
          {refs.map((r) => (
            <line key={r.label} x1={pad.l} x2={width - pad.r} y1={y(r.value)} y2={y(r.value)} stroke={r.color} strokeWidth={1.5} strokeDasharray="1 0" opacity={0.85} />
          ))}
          {blind != null && <circle cx={pad.l} cy={y(blind)} r={5} fill="var(--color-surface)" stroke="var(--color-ink-2)" strokeWidth={2} />}
          {area && <path d={area} fill="url(#live-fill)" />}
          {pts.length > 1 && <path d={linePath(pts)} fill="none" stroke="var(--color-engine)" strokeWidth={2} strokeLinejoin="round" />}
          <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r={4.5} fill="var(--color-engine)" stroke="var(--color-surface)" strokeWidth={2}>
            {s.status === "running" && <animate attributeName="r" values="4.5;7;4.5" dur="1.6s" repeatCount="indefinite" />}
          </circle>
          <EdgeLabels
            x={width - pad.r + 8}
            top={pad.t}
            bottom={height - pad.b}
            labels={[
              { y: pts[pts.length - 1][1], text: `Engine ${pct(path[path.length - 1], 1)}`, color: "var(--color-ink)", bold: true },
              ...refs.map((r) => ({ y: y(r.value), text: `${r.label} ${pct(r.value, 1)}` })),
              ...(blind != null ? [{ y: y(blind), text: `Blind ${pct(blind, 1)}` }] : []),
            ]}
          />
          {hover != null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={height - pad.b} stroke="var(--color-ink-2)" opacity={0.6} />
              <circle cx={x(hover)} cy={y(path[hover])} r={4} fill="var(--color-engine)" stroke="var(--color-surface)" strokeWidth={2} />
            </g>
          )}
          <rect x={pad.l} y={pad.t} width={Math.max(0, width - pad.l - pad.r)} height={height - pad.t - pad.b} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
        </svg>
        {path.length <= 1 && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center pr-28 text-center text-xs text-muted">
            {s.status === "running" ? (s.round === 0 ? "Blind round: agents forecast alone, no price shown, no trades." : "Waiting for the first trade...") : s.status === "idle" ? "No run on screen." : "This run made no trades."}
          </div>
        )}
        {hover != null && (
          <Tooltip x={x(hover)} y={y(path[hover])} width={width}>
            <TipRow color="var(--color-engine)" value={pct(path[hover], 1)} label={hover === 0 ? "opening price" : `after trade ${hover}`} />
            {trade && trade.type === "trade" && (
              <div className="mt-1 border-t border-line pt-1 text-ink-2">
                <div className="font-mono text-[11px] text-ink">{shortModel(trade.agent_id.split("::")[0])}</div>
                <div>
                  {trade.agent_id.split("::")[1]} bought <span className="text-ink">{trade.side}</span>, round {trade.round}
                </div>
                <div className="tnum">
                  {trade.shares.toFixed(1)} shares for {trade.cost.toFixed(1)} credits
                </div>
              </div>
            )}
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend
          items={[
            { label: "Engine price (LMSR)", color: "var(--color-engine)" },
            { label: "Blind round-0 average", color: "var(--color-ink-2)", kind: "ring" },
            ...refs.map((r) => ({ label: r.label, color: r.color })),
          ]}
        />
      </div>
    </div>
  );
}

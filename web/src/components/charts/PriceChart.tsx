import { useMemo, useState } from "react";
import type { Run } from "../../lib/types";
import { pct, shortModel } from "../../lib/format";
import { EdgeLabels, Legend, TableView, TipRow, Tooltip, YGrid, linePath, scale, useWidth, type Pad } from "./primitives";

export interface Reference {
  label: string;
  value: number;
  color: string;
}

/** LMSR price after every trade, with round boundaries and external venue reference lines. */
export function PriceChart({ run, revealed, references }: { run: Run; revealed: number; references: Reference[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const height = 300;
  const pad: Pad = { t: 16, r: 118, b: 30, l: 44 };
  const path = run.price_path;
  const n = path.length - 1;
  const x = scale(0, Math.max(n, 1), pad.l, width - pad.r);
  const y = scale(0, 1, height - pad.b, pad.t);
  const shown = Math.min(revealed, n);

  const boundaries = useMemo(() => {
    const out: { round: number; index: number }[] = [];
    run.trades.forEach((t, i) => {
      if (!out.length || out[out.length - 1].round !== t.round) out.push({ round: t.round, index: i });
    });
    return out;
  }, [run]);

  const pts = path.slice(0, shown + 1).map((p, i) => [x(i), y(p)] as [number, number]);
  const area = pts.length > 1 ? `${linePath(pts)}L${pts[pts.length - 1][0]},${y(0)}L${pts[0][0]},${y(0)}Z` : "";
  const blind = run.blind_average;

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - rect.left) / rect.width) * n);
    setHover(Math.max(0, Math.min(shown, i)));
  };
  const trade = hover != null && hover > 0 ? run.trades[hover - 1] : null;

  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block overflow-visible" role="img" aria-label="Market price after each trade">
          <defs>
            <linearGradient id="price-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="var(--color-engine)" stopOpacity={0.28} />
              <stop offset="100%" stopColor="var(--color-engine)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <YGrid y={y} width={width} pad={pad} />
          {boundaries.map((b) => (
            <g key={b.round}>
              <line x1={x(b.index)} x2={x(b.index)} y1={pad.t} y2={height - pad.b} stroke="var(--color-axis)" strokeWidth={1} />
              <text x={x(b.index) + 6} y={height - pad.b + 16} fontSize={11} fill="var(--color-muted)">
                Round {b.round}
              </text>
            </g>
          ))}
          {references.map((r) => (
            <line key={r.label} x1={pad.l} x2={width - pad.r} y1={y(r.value)} y2={y(r.value)} stroke={r.color} strokeWidth={1.5} opacity={0.9} />
          ))}
          {blind != null && <circle cx={pad.l} cy={y(blind)} r={5} fill="var(--color-surface)" stroke="var(--color-ink-2)" strokeWidth={2} />}
          {area && <path d={area} fill="url(#price-fill)" />}
          {pts.length > 1 && <path d={linePath(pts)} fill="none" stroke="var(--color-engine)" strokeWidth={2} strokeLinejoin="round" />}
          {pts.length > 0 && <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r={4.5} fill="var(--color-engine)" stroke="var(--color-surface)" strokeWidth={2} />}
          <EdgeLabels
            x={width - pad.r + 8}
            top={pad.t}
            bottom={height - pad.b}
            labels={[
              ...(pts.length ? [{ y: pts[pts.length - 1][1], text: `Engine ${pct(path[shown], 1)}`, color: "var(--color-ink)", bold: true }] : []),
              ...references.map((r) => ({ y: y(r.value), text: `${r.label} ${pct(r.value, 1)}` })),
              ...(blind != null ? [{ y: y(blind), text: `Blind ${pct(blind, 1)}` }] : []),
            ]}
          />
          {hover != null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={height - pad.b} stroke="var(--color-ink-2)" strokeWidth={1} opacity={0.6} />
              <circle cx={x(hover)} cy={y(path[hover])} r={4} fill="var(--color-engine)" stroke="var(--color-surface)" strokeWidth={2} />
            </g>
          )}
          <rect x={pad.l} y={pad.t} width={Math.max(0, width - pad.l - pad.r)} height={height - pad.t - pad.b} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
        </svg>
        {hover != null && (
          <Tooltip x={x(hover)} y={y(path[hover])} width={width}>
            <TipRow color="var(--color-engine)" value={pct(path[hover], 1)} label={hover === 0 ? "opening price" : `after trade ${hover}`} />
            {trade && (
              <div className="mt-1 border-t border-line pt-1 text-ink-2">
                <div className="font-mono text-[11px] text-ink">{shortModel(trade.agent_id.split("::")[0])}</div>
                <div>
                  {trade.agent_id.split("::")[1]} bought <span className="text-ink">{trade.side}</span>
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
            { label: "Engine market price (LMSR)", color: "var(--color-engine)" },
            { label: "Blind round-0 average", color: "var(--color-ink-2)", kind: "ring" },
            ...references.map((r) => ({ label: r.label, color: r.color })),
          ]}
        />
      </div>
      <TableView
        caption={`${run.trades.length} trades`}
        head={["#", "round", "agent", "side", "shares", "credits", "price before", "price after"]}
        rows={run.trades.map((t, i) => [i + 1, t.round, t.agent_id, t.side, t.shares.toFixed(2), t.cost.toFixed(2), t.price_before.toFixed(3), t.price_after.toFixed(3)])}
      />
    </div>
  );
}

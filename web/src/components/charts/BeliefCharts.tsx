import { useMemo, useState } from "react";
import type { Run } from "../../lib/types";
import { agentRows, pct, shortModel } from "../../lib/format";
import { Legend, TableView, TipRow, Tooltip, YGrid, linePath, scale, useWidth, type Pad } from "./primitives";

/** Each agent's belief across rounds (thin, recessive) with the round-end market price emphasised. */
export function BeliefPaths({ run }: { run: Run }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const rows = useMemo(() => agentRows(run), [run]);
  const rounds = Math.max(0, ...run.forecasts.map((f) => f.round));
  const height = 260;
  const pad: Pad = { t: 14, r: 24, b: 30, l: 44 };
  const x = scale(0, Math.max(rounds, 1), pad.l + 8, width - pad.r);
  const y = scale(0, 1, height - pad.b, pad.t);

  // market price at the end of each round (round 0 = opening price)
  const roundEnd = useMemo(() => {
    const out = [run.price_path[0]];
    for (let r = 1; r <= rounds; r++) {
      const last = run.trades.map((t, i) => (t.round <= r ? i + 1 : -1)).filter((i) => i >= 0).pop();
      out.push(last != null ? run.price_path[last] : out[out.length - 1]);
    }
    return out;
  }, [run, rounds]);

  const hovered = rows.find((r) => r.id === hover);
  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block" role="img" aria-label="Agent beliefs by round">
          <YGrid y={y} width={width} pad={pad} />
          {Array.from({ length: rounds + 1 }, (_, r) => (
            <text key={r} x={x(r)} y={height - 8} textAnchor="middle" fontSize={11} fill="var(--color-muted)">
              {r === 0 ? "Blind" : `R${r}`}
            </text>
          ))}
          {rows.map((a) => {
            const pts = a.beliefs.map((p, r) => [x(r), y(p)] as [number, number]).filter(([, py]) => !Number.isNaN(py));
            const on = a.id === hover;
            return (
              <path
                key={a.id}
                d={linePath(pts)}
                fill="none"
                stroke={on ? "var(--color-ink)" : "var(--color-muted)"}
                strokeOpacity={on ? 1 : hover ? 0.12 : 0.35}
                strokeWidth={on ? 2 : 1}
              />
            );
          })}
          <path d={linePath(roundEnd.map((p, r) => [x(r), y(p)]))} fill="none" stroke="var(--color-engine)" strokeWidth={2.5} />
          {roundEnd.map((p, r) => (
            <circle key={r} cx={x(r)} cy={y(p)} r={4} fill="var(--color-engine)" stroke="var(--color-surface)" strokeWidth={2} />
          ))}
          {/* hit targets: one wide invisible stroke per agent */}
          {rows.map((a) => {
            const pts = a.beliefs.map((p, r) => [x(r), y(p)] as [number, number]).filter(([, py]) => !Number.isNaN(py));
            return (
              <path key={`hit-${a.id}`} d={linePath(pts)} fill="none" stroke="transparent" strokeWidth={10} onPointerEnter={() => setHover(a.id)} onPointerLeave={() => setHover(null)} />
            );
          })}
        </svg>
        {hovered && (
          <Tooltip x={x(rounds)} y={y(hovered.final)} width={width}>
            <div className="font-mono text-[11px] text-ink">{shortModel(hovered.model)}</div>
            <div className="mb-1 text-ink-2">{hovered.persona}</div>
            <TipRow color="var(--color-ink)" value={pct(hovered.blind)} label="blind" />
            <TipRow color="var(--color-ink)" value={pct(hovered.final)} label="final" />
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend items={[{ label: `Agent belief (${rows.length} agents)`, color: "var(--color-muted)" }, { label: "Market price at round end", color: "var(--color-engine)" }]} />
      </div>
      <TableView
        head={["agent", ...Array.from({ length: rounds + 1 }, (_, r) => (r ? `R${r}` : "blind"))]}
        rows={rows.map((a) => [a.id, ...a.beliefs.map((p) => (Number.isNaN(p) ? "n/a" : p.toFixed(3)))])}
      />
    </div>
  );
}

/** Distribution of blind vs final beliefs: did trading pull the crowd together? */
export function BeliefHistogram({ run }: { run: Run }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const rows = useMemo(() => agentRows(run), [run]);
  const bins = 10;
  const count = (vals: number[]) => {
    const c = new Array(bins).fill(0);
    vals.forEach((v) => (c[Math.min(bins - 1, Math.floor(v * bins))] += 1));
    return c;
  };
  const blind = count(rows.map((r) => r.blind).filter((v): v is number => v != null));
  const final = count(rows.map((r) => r.final));
  const max = Math.max(1, ...blind, ...final);
  const height = 260;
  const pad: Pad = { t: 14, r: 12, b: 30, l: 30 };
  const bw = (width - pad.l - pad.r) / bins;
  const y = scale(0, max, height - pad.b, pad.t);
  const barW = Math.max(3, bw / 2 - 3);

  return (
    <div>
      <div ref={ref} className="relative">
        <svg width={width} height={height} className="block" role="img" aria-label="Blind versus final belief distribution">
          {[0, Math.ceil(max / 2), max].map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--color-grid)" />
              <text x={pad.l - 6} y={y(t)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--color-muted)" className="tnum">
                {t}
              </text>
            </g>
          ))}
          {blind.map((c, i) => {
            const x0 = pad.l + i * bw + 2;
            return (
              <g key={i} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}>
                <rect x={x0 - 1} y={pad.t} width={bw - 2} height={height - pad.t - pad.b} fill="transparent" />
                {c > 0 && <rect x={x0} y={y(c)} width={barW} height={y(0) - y(c)} rx={2} fill="var(--color-ink-2)" opacity={hover === i ? 0.7 : 0.45} />}
                {final[i] > 0 && <rect x={x0 + barW + 2} y={y(final[i])} width={barW} height={y(0) - y(final[i])} rx={2} fill="var(--color-engine)" opacity={hover === i ? 1 : 0.9} />}
              </g>
            );
          })}
          {[0, 0.5, 1].map((t) => (
            <text key={t} x={pad.l + t * bins * bw} y={height - 10} textAnchor={t === 0 ? "start" : t === 1 ? "end" : "middle"} fontSize={11} fill="var(--color-muted)">
              {Math.round(t * 100)}%
            </text>
          ))}
        </svg>
        {hover != null && (
          <Tooltip x={pad.l + hover * bw + bw / 2} y={60} width={width}>
            <div className="mb-1 text-muted">
              {hover * 10}% to {(hover + 1) * 10}%
            </div>
            <TipRow color="var(--color-ink-2)" value={`${blind[hover]} agents`} label="blind" />
            <TipRow color="var(--color-engine)" value={`${final[hover]} agents`} label="final" />
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend items={[{ label: "Blind round 0", color: "var(--color-ink-2)", kind: "rect" }, { label: "Final round", color: "var(--color-engine)", kind: "rect" }]} />
      </div>
      <TableView head={["bucket", "blind", "final"]} rows={blind.map((c, i) => [`${i * 10}-${(i + 1) * 10}%`, c, final[i]])} />
    </div>
  );
}

import CountUp from "../reactbits/CountUp";
import { consensus, type TerminalState } from "../../lib/runstate";
import { pct, usdCost } from "../../lib/format";

/** Headline numbers for the run on screen: price, the three consensus readings, spend. */
export function ConsensusPanel({ s }: { s: TerminalState }) {
  const c = consensus(s);
  const budget = s.budget ?? 0;
  const spentFrac = budget ? Math.min(1, s.spent / budget) : 0;
  const venues = s.external.filter((q) => q.probability != null);
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
      <div className="col-span-2 rounded-xl border border-engine/40 bg-engine/[0.07] px-4 py-3 sm:col-span-1 xl:col-span-2">
        <div className="text-[10px] uppercase tracking-wider text-muted">Engine market price (YES)</div>
        <div className="mt-1 flex items-baseline gap-2">
          <span className="tnum text-4xl font-semibold tracking-tight text-engine">
            <CountUp key={s.runId ?? "none"} decimals={1} from={50} to={Math.round(s.price * 1000) / 10} duration={0.6} />
            <span className="text-xl">%</span>
          </span>
          <span className="font-mono text-[11px] text-muted">{s.pricePath.length > 1 ? `${s.pricePath.length - 1} trades` : "no trades yet"}</span>
        </div>
        {venues.length > 0 && (
          <div className="mt-1 font-mono text-[11px] text-ink-2">
            {venues.map((q) => `${q.source === "polymarket" ? "Polymarket" : "Kalshi"} ${pct(q.probability)}`).join(" . ")}
          </div>
        )}
      </div>
      <Tile label="Blind average" value={pct(c.blind)} sub="round 0, no price shown" />
      <Tile label="Mean belief now" value={pct(c.meanBelief)} sub={c.reported ? `${c.above} above / ${c.below} below price` : "awaiting forecasts"} />
      <Tile label="Reputation-weighted" value={pct(c.repWeighted)} sub={c.dispersion != null ? `belief spread sd ${(c.dispersion * 100).toFixed(1)} pts` : " "} />
      <div className="rounded-xl border border-line bg-surface-2/60 px-3 py-3">
        <div className="text-[10px] uppercase tracking-wider text-muted">Spend</div>
        <div className="tnum mt-1 text-lg font-semibold text-ink">{usdCost(s.spent)}</div>
        <div className="mt-1.5 h-1 rounded bg-grid">
          <div className={`h-1 rounded ${spentFrac > 0.85 ? "bg-warn" : "bg-ink-2"}`} style={{ width: `${spentFrac * 100}%` }} />
        </div>
        <div className="mt-1 text-[10.5px] text-muted">{budget ? `of ${usdCost(budget)} cap . ${s.calls} calls` : `${s.calls} calls`}</div>
      </div>
    </div>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface-2/60 px-3 py-3">
      <div className="text-[10px] uppercase tracking-wider text-muted">{label}</div>
      <div className="tnum mt-1 text-lg font-semibold text-ink">{value}</div>
      <div className="mt-0.5 truncate text-[10.5px] text-muted">{sub}</div>
    </div>
  );
}

import { useState } from "react";
import ShinyText from "../reactbits/ShinyText";
import { latestBelief, positionValue, type AgentLive, type TerminalState } from "../../lib/runstate";
import { shortModel } from "../../lib/format";

type Sort = "belief" | "pnl" | "moved" | "name";

/** One row per agent: belief vs market price, position and mark-to-market P&L. */
export function AgentBoard({ s, persona, onAgent, maxHeight = 640 }: { s: TerminalState; persona: (id: string) => string; onAgent: (id: string) => void; maxHeight?: number }) {
  const [sort, setSort] = useState<Sort>("belief");
  const rows = s.order.map((id) => s.agents[id]);
  const pnl = (a: AgentLive) => positionValue(a, s.price) - a.costPaid;
  const moved = (a: AgentLive) => {
    const l = latestBelief(a);
    return l != null && a.beliefs[0] != null ? Math.abs(l - a.beliefs[0]) : -1;
  };
  rows.sort((a, b) =>
    sort === "belief" ? (latestBelief(b) ?? -1) - (latestBelief(a) ?? -1) : sort === "pnl" ? pnl(b) - pnl(a) : sort === "moved" ? moved(b) - moved(a) : a.id.localeCompare(b.id),
  );
  const thinking = rows.filter((a) => a.thinking).length;

  return (
    <div className="min-w-0">
      <div className="mb-2 flex items-center gap-2">
        <span className="text-[11px] text-muted">{thinking ? `${thinking} of ${rows.length} thinking` : `${rows.length} agents`}</span>
        <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} className="ml-auto !py-1 text-[11px]" aria-label="Sort agents">
          <option value="belief">Sort: belief</option>
          <option value="pnl">Sort: P&amp;L (marked)</option>
          <option value="moved">Sort: moved since blind</option>
          <option value="name">Sort: name</option>
        </select>
      </div>
      <div className="overflow-y-auto rounded-xl border border-line" style={{ maxHeight }}>
        {rows.length === 0 && <div className="px-3 py-3 text-xs text-muted">No agents on screen.</div>}
        {rows.map((a) => {
          const p = latestBelief(a);
          const pl = pnl(a);
          const hasPos = a.yes > 0 || a.no > 0;
          return (
            <button key={a.id} onClick={() => onAgent(a.id)} className="block w-full border-b border-line px-3 py-2 text-left transition last:border-b-0 hover:bg-surface-2/70">
              <div className="flex items-baseline justify-between gap-2">
                <div className="min-w-0 truncate text-xs">
                  <span className="font-mono text-engine">{shortModel(a.model)}</span>
                  <span className="text-muted"> . </span>
                  <span className="text-ink-2">{persona(a.persona)}</span>
                </div>
                <div className="shrink-0 font-mono text-xs">
                  {a.thinking ? (
                    <ShinyText text="thinking" color="#898781" shineColor="#f0efec" speed={1.6} />
                  ) : a.failures.length && p == null ? (
                    <span className="text-critical">failed</span>
                  ) : (
                    <span className="tnum text-ink">{p == null ? "n/a" : `${(p * 100).toFixed(0)}%`}</span>
                  )}
                </div>
              </div>
              <div className="relative mt-1.5 h-1.5 rounded bg-grid">
                <span className="absolute top-[-3px] h-[12px] w-px bg-ink-2/70" style={{ left: `${s.price * 100}%` }} aria-hidden />
                {a.beliefs[0] != null && <span className="absolute top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-ink-2 bg-surface" style={{ left: `${a.beliefs[0] * 100}%` }} />}
                {p != null && <span className="absolute top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-engine transition-all duration-500" style={{ left: `${p * 100}%` }} />}
              </div>
              <div className="mt-1.5 flex justify-between font-mono text-[10.5px] text-muted">
                <span>{hasPos ? `${a.yes ? `${a.yes.toFixed(0)} YES` : ""}${a.yes && a.no ? " / " : ""}${a.no ? `${a.no.toFixed(0)} NO` : ""}` : "no position"}</span>
                <span className="tnum">{hasPos ? `P&L ${pl >= 0 ? "+" : "−"}${Math.abs(pl).toFixed(1)} cr` : a.bankroll != null ? `${a.bankroll.toFixed(0)} cr cash` : ""}</span>
              </div>
            </button>
          );
        })}
      </div>
      <p className="mt-2 text-[11px] leading-relaxed text-muted">
        Blue dot: latest belief. Hollow: blind belief. Tick: market price. P&amp;L marks open shares at the current price; credits are simulated.
      </p>
    </div>
  );
}

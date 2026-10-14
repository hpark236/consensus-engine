import { useEffect, useRef, useState } from "react";
import type { EngineEvent } from "../../lib/types";
import { clock, pct, shortModel, usdCost } from "../../lib/format";

type Filter = "all" | "forecast" | "trade" | "system";

const FILTERS: [Filter, string][] = [
  ["all", "All"],
  ["forecast", "Forecasts"],
  ["trade", "Trades"],
  ["system", "Rounds"],
];

function keep(e: EngineEvent, f: Filter) {
  if (f === "all") return true;
  if (f === "forecast") return e.type === "forecast" || e.type === "agent_failed";
  if (f === "trade") return e.type === "trade" || e.type === "hold";
  return !["forecast", "agent_failed", "trade", "hold"].includes(e.type);
}

/** Monospace event log of the run, newest at the bottom. Click a line to open that agent. */
export function EventTape({ events, persona, onAgent, height = 420 }: { events: EngineEvent[]; persona: (id: string) => string; onAgent: (id: string) => void; height?: number }) {
  const [filter, setFilter] = useState<Filter>("all");
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const shown = events.filter((e) => keep(e, filter));

  useEffect(() => {
    const el = box.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [shown.length]);

  return (
    <div className="min-w-0">
      <div className="mb-2 flex flex-wrap items-center gap-1">
        {FILTERS.map(([f, label]) => (
          <button key={f} onClick={() => setFilter(f)} className={`rounded-md px-2 py-1 text-[11px] transition ${filter === f ? "bg-surface-2 text-ink" : "text-muted hover:text-ink-2"}`}>
            {label}
          </button>
        ))}
        <span className="ml-auto font-mono text-[11px] text-muted">{events.length} events</span>
      </div>
      <div
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        className="overflow-y-auto overflow-x-hidden rounded-xl border border-line bg-page/70 py-1 font-mono text-[11.5px] leading-[1.55]"
        style={{ height }}
        role="log"
        aria-live="polite"
      >
        {shown.length === 0 && <div className="px-3 py-2 text-muted">No events yet.</div>}
        {shown.map((e, i) => (
          <Line key={e.seq ?? i} e={e} persona={persona} onAgent={onAgent} />
        ))}
      </div>
    </div>
  );
}

function Who({ id, persona, onAgent }: { id: string; persona: (id: string) => string; onAgent: (id: string) => void }) {
  const [model, p] = id.split("::");
  return (
    <button onClick={() => onAgent(id)} className="min-w-0 truncate text-left hover:underline">
      <span className="text-engine">{shortModel(model)}</span>
      <span className="text-muted"> . </span>
      <span className="text-ink-2">{persona(p)}</span>
    </button>
  );
}

function Line({ e, persona, onAgent }: { e: EngineEvent; persona: (id: string) => string; onAgent: (id: string) => void }) {
  const t = <span className="w-[62px] shrink-0 text-muted">{clock(e.t)}</span>;
  const row = "flex min-w-0 items-baseline gap-2 px-3 py-[1px] hover:bg-surface-2/60";
  const rnd = (r: number) => <span className="w-6 shrink-0 text-muted">R{r}</span>;
  switch (e.type) {
    case "run_started":
      return (
        <div className={`${row} text-ink`}>
          {t}
          <span>
            RUN START . {e.participants.length} agents . blind + {e.rounds} rounds . b {e.b.toLocaleString()} . Kelly x{e.kelly_fraction} . cap {usdCost(e.budget_usd)}
            {e.mode === "market_informed" && " . market-informed"}
            {e.excluded.length > 0 && ` . ${e.excluded.length} excluded (knowledge cutoff)`}
          </span>
        </div>
      );
    case "snapshot":
      return (
        <div className={`${row} text-ink-2`}>
          {t}
          <span>
            VENUES {e.phase === "run_start" ? "at start" : "at end"}:{" "}
            {e.quotes.length ? e.quotes.map((q) => `${q.source} ${pct(q.probability)}`).join(" . ") : "no quotes"}
            {e.errors.length > 0 && <span className="text-warn"> . {e.errors.length} failed</span>}
          </span>
        </div>
      );
    case "round_started":
      return (
        <div className="mt-1 flex items-baseline gap-2 border-t border-line px-3 pt-1 text-ink">
          {t}
          <span className="font-semibold tracking-wide">{e.round === 0 ? "ROUND 0 . BLIND . agents forecast alone" : `ROUND ${e.round} . price ${pct(e.price)}`}</span>
        </div>
      );
    case "round_finished":
      return (
        <div className={`${row} text-muted`}>
          {t}
          <span>
            round {e.round} closed{e.price != null && ` at ${pct(e.price)}`} . {e.n_trades} trades . spent {usdCost(e.spent_usd)}
          </span>
        </div>
      );
    case "forecast": {
      const moved = e.previous_p != null ? e.p - e.previous_p : null;
      return (
        <div className={row}>
          {t}
          {rnd(e.round)}
          <span className="w-[68px] shrink-0 text-ink-2">FORECAST</span>
          <span className="min-w-0 flex-1 truncate">
            <Who id={e.agent_id} persona={persona} onAgent={onAgent} />
          </span>
          <span className="tnum shrink-0 text-ink">p {e.p.toFixed(2)}</span>
          <span className="tnum hidden w-[54px] shrink-0 text-right text-muted sm:inline">{moved == null ? "" : `${moved >= 0 ? "+" : "−"}${Math.abs(moved * 100).toFixed(0)}pt`}</span>
          <span className="hidden w-[48px] shrink-0 text-muted md:inline">{e.confidence}</span>
        </div>
      );
    }
    case "trade":
      return (
        <div className={row}>
          {t}
          {rnd(e.round)}
          <span className={`w-[68px] shrink-0 font-semibold ${e.side === "YES" ? "text-good" : "text-serious"}`}>BUY {e.side}</span>
          <span className="min-w-0 flex-1 truncate">
            <Who id={e.agent_id} persona={persona} onAgent={onAgent} />
          </span>
          <span className="tnum shrink-0 text-ink">{e.shares.toFixed(1)} sh</span>
          <span className="tnum hidden shrink-0 text-ink-2 sm:inline">{e.cost.toFixed(1)} cr</span>
          <span className="tnum hidden shrink-0 text-muted md:inline">
            {e.price_before.toFixed(3)}→{e.price_after.toFixed(3)}
          </span>
        </div>
      );
    case "hold":
      return (
        <div className={`${row} text-muted`}>
          {t}
          {rnd(e.round)}
          <span className="w-[68px] shrink-0">HOLD</span>
          <span className="min-w-0 flex-1 truncate">
            <Who id={e.agent_id} persona={persona} onAgent={onAgent} />
          </span>
          <span className="hidden shrink-0 truncate md:inline">{e.reason}</span>
        </div>
      );
    case "agent_failed":
      return (
        <div className={`${row} text-critical`}>
          {t}
          {rnd(e.round)}
          <span className="w-[68px] shrink-0">FAILED</span>
          <span className="min-w-0 flex-1 truncate">
            <Who id={e.agent_id} persona={persona} onAgent={onAgent} />
          </span>
          <span className="hidden shrink-0 truncate md:inline">{e.error.slice(0, 80)}</span>
        </div>
      );
    case "run_finished":
      return (
        <div className={`mt-1 border-t border-line px-3 pt-1 ${e.status === "completed" ? "text-ink" : "text-warn"}`}>
          {t}{" "}
          <span className="font-semibold">
            RUN {e.status === "completed" ? "COMPLETE" : e.status === "aborted_budget" ? "STOPPED: BUDGET CAP" : "STOPPED BY USER"}
          </span>{" "}
          . market {pct(e.final_price)} . blind avg {pct(e.blind_average)} . rep-weighted {pct(e.reputation_weighted_average)} . {e.n_trades} trades . {e.llm_calls} calls . {usdCost(e.spent_usd)}
        </div>
      );
    case "run_error":
      return (
        <div className={`${row} text-critical`}>
          {t}
          <span>RUN ERROR . {e.error}</span>
        </div>
      );
  }
}

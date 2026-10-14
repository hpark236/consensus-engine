import { useEffect } from "react";
import { latestBelief, positionValue, type AgentLive } from "../../lib/runstate";
import { Link, agentPath } from "../../lib/router";
import { pct, usdCost } from "../../lib/format";
import type { ForecastEvent, HoldEvent, TradeEvent } from "../../lib/types";
import { Tag } from "../ui";

/** Side sheet with one agent's full thought process in this run, round by round. */
export function AgentDrawer({ a, price, persona, onClose }: { a: AgentLive; price: number; persona: (id: string) => string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const value = positionValue(a, price);
  const rounds = [...new Set([...a.forecasts.map((f) => f.round), ...a.failures.map((f) => f.round)])].sort((x, y) => x - y);
  const p = latestBelief(a);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-[2px]" onClick={onClose}>
      <aside
        className="flex h-full w-full max-w-[560px] flex-col border-l border-line bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label={`Agent ${a.id}`}
      >
        <header className="border-b border-line px-5 py-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="truncate font-mono text-sm text-engine">{a.model}</div>
              <div className="text-lg font-semibold text-ink">{persona(a.persona)}</div>
            </div>
            <button onClick={onClose} className="rounded-md border border-line px-2.5 py-1 text-xs text-ink-2 hover:text-ink" aria-label="Close">
              Close
            </button>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <Mini label="Belief now" value={p == null ? "n/a" : pct(p, 0)} />
            <Mini label="Cash" value={a.bankroll == null ? "n/a" : `${a.bankroll.toFixed(0)} cr`} sub={a.bankrollStart != null ? `from ${a.bankrollStart.toFixed(0)}` : undefined} />
            <Mini label="Position" value={a.yes || a.no ? `${a.yes ? `${a.yes.toFixed(0)}Y` : ""}${a.yes && a.no ? " " : ""}${a.no ? `${a.no.toFixed(0)}N` : ""}` : "none"} sub={a.costPaid ? `cost ${a.costPaid.toFixed(0)} cr` : undefined} />
            <Mini label="Marked P&L" value={a.costPaid ? `${value - a.costPaid >= 0 ? "+" : "−"}${Math.abs(value - a.costPaid).toFixed(1)}` : "0"} sub={`at ${pct(price, 1)}`} />
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <Tag>reputation {a.reputation.toFixed(3)}</Tag>
            {a.leakage && <Tag tone="critical">leakage flagged</Tag>}
            <Link to={agentPath(a.id)} onClick={onClose} className="ml-auto text-xs text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
              Full history across runs
            </Link>
          </div>
        </header>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
          {rounds.length === 0 && <p className="text-sm text-muted">{a.thinking ? "Waiting for this agent's first forecast..." : "No forecasts from this agent in this run."}</p>}
          {rounds.map((r) => (
            <RoundCard
              key={r}
              round={r}
              f={a.forecasts.find((x) => x.round === r)}
              trade={a.trades.filter((x) => x.round === r)}
              hold={a.holds.find((x) => x.round === r)}
              failure={a.failures.find((x) => x.round === r)?.error}
            />
          ))}
          {a.thinking && rounds.length > 0 && <p className="font-mono text-xs text-muted">Thinking about the next round...</p>}
        </div>
      </aside>
    </div>
  );
}

function Mini({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2/60 px-2.5 py-2">
      <div className="text-[10px] uppercase tracking-wider text-muted">{label}</div>
      <div className="tnum mt-0.5 text-sm font-semibold text-ink">{value}</div>
      {sub && <div className="text-[10px] text-muted">{sub}</div>}
    </div>
  );
}

export function RoundCard({ round, f, trade, hold, failure }: { round: number; f?: ForecastEvent; trade: TradeEvent[]; hold?: HoldEvent; failure?: string }) {
  return (
    <section className="rounded-xl border border-line bg-surface-2/40">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-4 py-2.5">
        <div className="font-mono text-xs font-semibold text-ink">{round === 0 ? "ROUND 0 . BLIND" : `ROUND ${round}`}</div>
        <div className="font-mono text-[11px] text-muted">
          {f?.market_price_seen != null ? `saw price ${pct(f.market_price_seen, 1)}` : round === 0 ? "no price shown" : ""}
          {f?.previous_p != null && ` . previous ${pct(f.previous_p, 0)}`}
        </div>
      </div>
      <div className="space-y-3 px-4 py-3">
        {failure && !f && <p className="text-xs text-critical">Call failed: {failure}</p>}
        {f && (
          <>
            <div className="flex flex-wrap items-end gap-x-4 gap-y-1">
              <div>
                <div className="text-[10px] uppercase tracking-wider text-muted">belief</div>
                <div className="tnum text-2xl font-semibold text-ink">{pct(f.p, 0)}</div>
              </div>
              <Tag>{f.confidence} confidence</Tag>
              <span className="ml-auto font-mono text-[10.5px] text-muted">
                {f.cached ? "cached . $0" : usdCost(f.cost_usd)}
                {f.input_tokens ? ` . ${f.input_tokens} in / ${f.output_tokens} out` : ""}
                {f.attempts > 1 ? ` . ${f.attempts} attempts` : ""}
              </span>
            </div>
            <div>
              <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Thought process</div>
              {f.reasoning ? (
                <details open className="group">
                  <summary className="cursor-pointer select-none text-[11px] text-muted hover:text-ink-2">model reasoning ({f.reasoning.split(/\s+/).length} words)</summary>
                  <p className="mt-1.5 whitespace-pre-wrap rounded-lg border border-line bg-page/70 p-3 font-mono text-[11.5px] leading-relaxed text-ink-2">{f.reasoning}</p>
                </details>
              ) : (
                <p className="rounded-lg border border-dashed border-line px-3 py-2 text-[11px] text-muted">This model did not return its reasoning text for this call. Only its stated rationale is available.</p>
              )}
            </div>
            <div>
              <div className="mb-1 text-[10px] uppercase tracking-wider text-muted">Rationale</div>
              <p className="text-sm leading-relaxed text-ink">{f.rationale}</p>
            </div>
          </>
        )}
        {trade.map((t, i) => (
          <TradeMath key={i} t={t} />
        ))}
        {hold && !trade.length && (
          <div className="rounded-lg border border-line px-3 py-2 text-xs text-muted">
            <span className="font-semibold text-ink-2">Held.</span> {hold.reason}. Belief {pct(hold.belief, 0)} vs price {pct(hold.price, 1)}.
          </div>
        )}
      </div>
    </section>
  );
}

/** The engine's sizing, step by step, so every purchase can be checked by hand. */
export function TradeMath({ t }: { t: TradeEvent }) {
  const q = t.price_before;
  const edge = t.belief != null ? t.belief - q : null;
  return (
    <div className={`rounded-lg border px-3 py-2.5 text-xs ${t.side === "YES" ? "border-good/40" : "border-serious/40"}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className={`font-mono font-semibold ${t.side === "YES" ? "text-good" : "text-serious"}`}>BUY {t.side}</span>
        <span className="tnum text-ink">
          {t.shares.toFixed(2)} shares for {t.cost.toFixed(2)} credits
        </span>
      </div>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 font-mono text-[11px] text-ink-2">
        {edge != null && (
          <>
            <dt className="text-muted">edge</dt>
            <dd className="tnum">
              p − q = {t.belief!.toFixed(3)} − {q.toFixed(3)} = {edge >= 0 ? "+" : "−"}
              {Math.abs(edge).toFixed(3)}
            </dd>
          </>
        )}
        {t.full_kelly != null && (
          <>
            <dt className="text-muted">full Kelly</dt>
            <dd className="tnum">
              f* = {t.side === "YES" ? "(p − q) / (1 − q)" : "(q − p) / q"} = {t.full_kelly.toFixed(3)}
            </dd>
          </>
        )}
        {t.stake != null && t.bankroll_before != null && (
          <>
            <dt className="text-muted">stake</dt>
            <dd className="tnum">
              {t.kelly_fraction ?? "k"} × {t.full_kelly?.toFixed(3)} × {t.bankroll_before.toFixed(1)} = {t.stake.toFixed(2)} cr
            </dd>
          </>
        )}
        {t.capped_at_belief != null && (
          <>
            <dt className="text-muted">cap</dt>
            <dd>{t.capped_at_belief ? "size cut so the price stops at the agent's own belief" : "stake bound, belief cap not reached"}</dd>
          </>
        )}
        <dt className="text-muted">price</dt>
        <dd className="tnum">
          {t.price_before.toFixed(3)} → {t.price_after.toFixed(3)}
        </dd>
      </dl>
    </div>
  );
}

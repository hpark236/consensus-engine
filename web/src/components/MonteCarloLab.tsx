import { useDeferredValue, useMemo, useState } from "react";
import { brier, mean, runMonteCarlo, type MCParams } from "../lib/montecarlo";
import { FanChart, OutcomeDistribution } from "./charts/MonteCarloCharts";
import { Card, CardTitle, Section, Stat } from "./ui";

interface Control {
  key: keyof MCParams;
  label: string;
  min: number;
  max: number;
  step: number;
  fmt: (v: number) => string;
  log?: boolean;
}

const CONTROLS: Control[] = [
  { key: "trueP", label: "True probability", min: 0.05, max: 0.95, step: 0.01, fmt: (v) => `${Math.round(v * 100)}%` },
  { key: "agents", label: "Agents", min: 5, max: 60, step: 1, fmt: (v) => `${v}` },
  { key: "rounds", label: "Trading rounds", min: 1, max: 6, step: 1, fmt: (v) => `${v}` },
  { key: "noise", label: "Belief noise (logit sd)", min: 0.1, max: 2.5, step: 0.05, fmt: (v) => v.toFixed(2) },
  { key: "anchoring", label: "Herding toward price", min: 0, max: 0.8, step: 0.05, fmt: (v) => `${Math.round(v * 100)}%` },
  { key: "b", label: "Liquidity b", min: 100, max: 5000, step: 50, fmt: (v) => v.toLocaleString() },
  { key: "kellyFraction", label: "Kelly fraction", min: 0.05, max: 1, step: 0.05, fmt: (v) => v.toFixed(2) },
  { key: "trials", label: "Trials", min: 50, max: 1000, step: 50, fmt: (v) => `${v}` },
];

const DEFAULTS: MCParams = { trueP: 0.68, agents: 30, rounds: 3, noise: 1.0, anchoring: 0.3, b: 1000, kellyFraction: 0.25, bankroll: 1000, trials: 400, seed: 7 };

export function MonteCarloLab() {
  const [params, setParams] = useState<MCParams>(DEFAULTS);
  const deferred = useDeferredValue(params);
  const result = useMemo(() => runMonteCarlo(deferred), [deferred]);
  const stale = deferred !== params;

  const stats = useMemo(() => {
    const err = (xs: number[]) => mean(xs.map((x) => Math.abs(x - deferred.trueP)));
    const sc = (xs: number[]) => mean(xs.map((x, i) => brier(x, result.outcomes[i])));
    const wins = result.finalPrices.filter((p, i) => Math.abs(p - deferred.trueP) < Math.abs(result.blindAverages[i] - deferred.trueP)).length;
    return {
      errMarket: err(result.finalPrices),
      errBlind: err(result.blindAverages),
      errSingle: err(result.singleAgent),
      brierMarket: sc(result.finalPrices),
      brierBlind: sc(result.blindAverages),
      brierSingle: sc(result.singleAgent),
      winRate: wins / result.finalPrices.length,
    };
  }, [result, deferred.trueP]);

  return (
    <Section
      id="montecarlo"
      kicker="Mechanism lab"
      title="Stress-test the market rules, thousands of markets at a time"
      intro={
        <>
          This is a tuning tool, not the product. Real runs take weeks to score because the answer is unknown until the question resolves; here the answer is known in advance, so you can check whether
          the market rules beat a simple average before spending on model calls. Synthetic agents, no LLM: each trial draws {params.agents} noisy forecasters around a true probability, runs a blind round and {params.rounds} trading round{params.rounds > 1 ? "s" : ""}, and
          records the price after every turn. It uses the same LMSR and fractional-Kelly code as the engine (a TypeScript port), so you can see how liquidity, herding and sizing change what the market
          converges to.
        </>
      }
    >
      <Card className="mb-4">
        <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
          {CONTROLS.map((c) => (
            <label key={c.key} className="block">
              <div className="mb-2 flex items-baseline justify-between text-xs">
                <span className="text-muted">{c.label}</span>
                <span className="tnum font-mono text-ink">{c.fmt(params[c.key] as number)}</span>
              </div>
              <input type="range" min={c.min} max={c.max} step={c.step} value={params[c.key] as number} onChange={(e) => setParams((p) => ({ ...p, [c.key]: Number(e.target.value) }))} aria-label={c.label} />
            </label>
          ))}
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-line pt-4">
          <button onClick={() => setParams((p) => ({ ...p, seed: (p.seed * 9301 + 49297) % 233280 }))} className="rounded-lg border border-engine/60 bg-engine/10 px-3 py-1.5 text-xs font-semibold text-engine transition hover:bg-engine/20">
            Re-roll random seed
          </button>
          <button onClick={() => setParams(DEFAULTS)} className="rounded-lg border border-line px-3 py-1.5 text-xs text-ink-2 transition hover:text-ink">
            Reset
          </button>
          <span className="font-mono text-xs text-muted">
            seed {params.seed} . {(params.trials * params.agents * params.rounds).toLocaleString()} simulated turns
          </span>
        </div>
      </Card>

      <div className={`transition-opacity ${stale ? "opacity-60" : "opacity-100"}`}>
        <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Market error vs truth" value={stats.errMarket.toFixed(3)} sub="mean |final price - true p|" accent="var(--color-engine)" />
          <Stat label="Blind average error" value={stats.errBlind.toFixed(3)} sub="mean |avg belief - true p|" />
          <Stat label="Single-agent error" value={stats.errSingle.toFixed(3)} sub="one forecaster alone" />
          <Stat label="Market beats blind avg" value={`${Math.round(stats.winRate * 100)}%`} sub="of trials, closer to truth" />
        </div>
        <Card>
          <CardTitle note={`${params.trials} trials . 24 sample paths drawn faintly`}>Price fan across all trials</CardTitle>
          <FanChart result={result} trueP={deferred.trueP} agents={deferred.agents} />
        </Card>
        <div className="mt-4 grid gap-4 lg:grid-cols-[1.4fr_1fr]">
          <Card>
            <CardTitle note="final price vs blind average, per trial">Where trials ended</CardTitle>
            <OutcomeDistribution result={result} trueP={deferred.trueP} />
          </Card>
          <Card>
            <CardTitle note="lower is better . outcomes drawn from the true probability">Brier score by method</CardTitle>
            <BrierBars rows={[
              { label: "Engine market price", value: stats.brierMarket, color: "var(--color-engine)" },
              { label: "Blind average", value: stats.brierBlind, color: "var(--color-ink-2)" },
              { label: "Single agent", value: stats.brierSingle, color: "var(--color-muted)" },
            ]} />
            <p className="mt-4 text-xs leading-relaxed text-muted">
              The irreducible Brier for a perfectly calibrated forecaster here is {(deferred.trueP * (1 - deferred.trueP)).toFixed(3)}. Gaps between methods are what aggregation buys; with few trials they
              are mostly noise.
            </p>
          </Card>
        </div>
      </div>
    </Section>
  );
}

function BrierBars({ rows }: { rows: { label: string; value: number; color: string }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 0.3);
  return (
    <div className="space-y-3">
      {rows.map((r) => (
        <div key={r.label}>
          <div className="mb-1 flex justify-between text-xs">
            <span className="text-ink-2">{r.label}</span>
            <span className="tnum font-mono text-ink">{r.value.toFixed(4)}</span>
          </div>
          <div className="h-2 rounded bg-grid">
            <div className="h-2 rounded" style={{ width: `${(r.value / max) * 100}%`, background: r.color }} />
          </div>
        </div>
      ))}
    </div>
  );
}

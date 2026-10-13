import Silk from "./reactbits/Silk";
import CountUp from "./reactbits/CountUp";
import DecryptedText from "./reactbits/DecryptedText";
import StarBorder from "./reactbits/StarBorder";
import type { EngineExport, Question, Run } from "../lib/types";
import { daysUntil, pct } from "../lib/format";
import { Tag } from "./ui";

export function Hero({ data, question, run }: { data: EngineExport; question: Question; run: Run }) {
  const comparison = data.comparisons.find((c) => c.run_id === run.id);
  const days = daysUntil(question.resolves_at);
  return (
    <header id="overview" className="relative isolate overflow-hidden border-b border-line">
      <div className="absolute inset-0 -z-20 opacity-95">
        <Silk color="#1d4f9a" sheenColor="#8fbfff" speed={3} scale={1.1} noiseIntensity={1.2} rotation={0.2} />
      </div>
      <div className="absolute inset-0 -z-10 bg-gradient-to-b from-page/10 via-page/55 to-page" />
      <div className="grid-bg absolute inset-0 -z-10 opacity-60" />

      <div className="mx-auto grid max-w-7xl gap-10 px-4 pb-16 pt-28 sm:px-6 lg:grid-cols-[1.25fr_1fr] lg:pb-24 lg:pt-36">
        <div>
          <div className="mb-5 flex flex-wrap gap-2">
            <Tag tone="engine">Synthetic prediction market</Tag>
            <Tag>Simulated credits only</Tag>
            <Tag>Forecast, not a wager</Tag>
          </div>
          <h1 className="text-4xl font-semibold leading-[1.05] tracking-tight text-ink sm:text-6xl">
            A market of AI forecasters,
            <br />
            <span className="text-engine">priced to the truth.</span>
          </h1>
          <p className="mt-6 max-w-xl text-base leading-relaxed text-ink-2">
            {data.config.models.length} model families and {data.config.personas.length} analyst personas trade a logarithmic market scoring rule with fractional Kelly sizing. Every forecast is scored; agents that
            forecast well accumulate capital and move prices more.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <StarBorder as="a" href="#replay" color="#3987e5" backgroundColor="#0e1117" textColor="#f0efec">
              Replay the simulation
            </StarBorder>
            <StarBorder as="a" href="#montecarlo" color="#c3c2b7" backgroundColor="#0e1117" textColor="#f0efec">
              Run the Monte Carlo lab
            </StarBorder>
          </div>
        </div>

        <div className="rounded-2xl border border-line bg-surface/80 p-6 shadow-2xl backdrop-blur-md">
          <div className="flex items-center justify-between gap-2 text-[11px] uppercase tracking-wider text-muted">
            <span className="font-mono">{question.id}</span>
            <span>{days >= 0 ? `resolves in ${days}d` : `resolved ${question.resolves_at}`}</span>
          </div>
          <p className="mt-3 min-h-[3.5rem] text-lg font-medium leading-snug text-ink">
            <DecryptedText text={question.text} animateOn="view" sequential speed={18} revealDirection="start" encryptedClassName="text-muted" />
          </p>
          <div className="mt-6 flex items-end gap-3">
            <div className="text-6xl font-semibold tracking-tight text-engine sm:text-7xl">
              <CountUp decimals={1} to={Math.round(run.final_price * 1000) / 10} duration={1.6} />
              <span className="text-3xl">%</span>
            </div>
            <div className="pb-2 text-xs leading-tight text-muted">
              engine market
              <br />
              price (YES)
            </div>
          </div>
          <div className="mt-6 grid grid-cols-2 gap-3 text-sm">
            <Mini label="Blind round-0 avg" value={pct(run.blind_average)} />
            <Mini label="Reputation-weighted" value={pct(run.reputation_weighted_average)} />
            {comparison?.externals.map((e) => (
              <Mini key={e.source} label={e.source === "polymarket" ? "Polymarket" : "Kalshi"} value={pct(e.probability)} color={e.source === "polymarket" ? "var(--color-poly)" : "var(--color-kalshi)"} />
            ))}
          </div>
          {data.provenance === "mock" && (
            <p className="mt-5 border-t border-line pt-4 text-xs leading-relaxed text-warn">
              Engine output here comes from the mock provider: deterministic placeholder forecasts, not model reasoning. Public market prices are real read-only quotes.
            </p>
          )}
        </div>
      </div>
    </header>
  );
}

function Mini({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2/70 px-3 py-2">
      <div className="flex items-center gap-1.5 text-[11px] text-muted">
        {color && <span className="inline-block h-[2px] w-3 rounded" style={{ background: color }} />}
        {label}
      </div>
      <div className="mt-0.5 text-lg font-semibold text-ink">{value}</div>
    </div>
  );
}

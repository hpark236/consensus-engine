import { useEffect, useMemo, useState } from "react";
import type { EngineExport } from "./lib/types";
import { utcStamp } from "./lib/format";
import { Hero } from "./components/Hero";
import { Replay } from "./components/Replay";
import { MonteCarloLab } from "./components/MonteCarloLab";
import { Agents } from "./components/Agents";
import { Venues } from "./components/Venues";
import { TrackRecord } from "./components/TrackRecord";
import { ApiAccess, Pipeline } from "./components/Pipeline";

const NAV = [
  ["replay", "Replay"],
  ["montecarlo", "Monte Carlo"],
  ["agents", "Agents"],
  ["venues", "Venues"],
  ["track-record", "Track record"],
  ["pipeline", "Pipeline"],
  ["api", "API"],
] as const;

export default function App() {
  const [data, setData] = useState<EngineExport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [questionId, setQuestionId] = useState<string>("");
  const [runId, setRunId] = useState<string>("");

  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}data/engine.json`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d: EngineExport) => {
        setData(d);
        // feature the question with the most linked venues, then the most runs
        const withRuns = d.questions.filter((q) => q.run_ids.length);
        const featured = [...withRuns].sort((a, b) => b.external_refs.length - a.external_refs.length || b.run_ids.length - a.run_ids.length)[0];
        if (featured) {
          setQuestionId(featured.id);
          setRunId(featured.run_ids[0]);
        }
      })
      .catch((e) => setError(String(e)));
  }, []);

  const questions = useMemo(() => data?.questions ?? [], [data]);
  const question = questions.find((q) => q.id === questionId);
  const run = data && runId ? data.runs[runId] : undefined;

  if (error) return <Shell><p className="p-10 text-critical">Could not load engine snapshot: {error}. Run `consensus-engine export-ui` first.</p></Shell>;
  if (!data) return <Shell><p className="p-10 font-mono text-sm text-muted">Loading engine snapshot...</p></Shell>;
  if (!question || !run)
    return (
      <Shell data={data}>
        <p className="mx-auto max-w-3xl p-10 text-ink-2">The snapshot has no runs yet. Run a question with `consensus-engine run-question`, then `consensus-engine export-ui`.</p>
      </Shell>
    );

  return (
    <Shell data={data}>
      <Hero data={data} question={question} run={run} />
      <Provenance data={data} />
      <Replay
        data={data}
        questions={questions}
        questionId={questionId}
        runId={runId}
        onQuestion={(id) => {
          setQuestionId(id);
          setRunId(questions.find((q) => q.id === id)!.run_ids[0]);
        }}
        onRun={setRunId}
      />
      <Divider />
      <MonteCarloLab />
      <Divider />
      <Agents data={data} run={run} />
      <Divider />
      <Venues data={data} />
      <Divider />
      <TrackRecord data={data} />
      <Divider />
      <Pipeline data={data} />
      <ApiAccess />
      <Footer data={data} />
    </Shell>
  );
}

function Shell({ data, children }: { data?: EngineExport; children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-page text-ink">
      <nav className="fixed inset-x-0 top-0 z-50 border-b border-line bg-page/70 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-4 sm:px-6">
          <a href="#overview" className="shrink-0 font-mono text-[13px] font-semibold tracking-[0.18em] text-ink">
            CONSENSUS<span className="text-engine">//</span>ENGINE
          </a>
          <div className="hidden flex-1 items-center gap-5 text-xs text-ink-2 md:flex">
            {NAV.map(([id, label]) => (
              <a key={id} href={`#${id}`} className="transition hover:text-ink">
                {label}
              </a>
            ))}
          </div>
          {data && (
            <div className="ml-auto hidden font-mono text-[11px] text-muted sm:block">
              SNAPSHOT {utcStamp(data.generated_at).toUpperCase()} .{" "}
              <span className={data.provenance === "live" ? "text-good" : "text-warn"}>{data.provenance === "live" ? "LIVE MODELS" : "MOCK ENGINE"}</span>
            </div>
          )}
        </div>
      </nav>
      {children}
    </div>
  );
}

function Provenance({ data }: { data: EngineExport }) {
  if (data.provenance === "live") return null;
  return (
    <div className="border-b border-line bg-warn/[0.05]">
      <div className="mx-auto flex max-w-7xl flex-col gap-1 px-4 py-3 text-xs text-ink-2 sm:flex-row sm:items-center sm:gap-3 sm:px-6">
        <span className="shrink-0 font-mono font-semibold uppercase tracking-wider text-warn">Data provenance</span>
        <span>
          Engine forecasts on this page come from the <span className="text-ink">mock provider</span> (deterministic placeholders, not model reasoning): live model runs are unavailable until an OpenRouter key
          is configured. Polymarket and Kalshi prices are real read-only quotes.
        </span>
      </div>
    </div>
  );
}

function Divider() {
  return <div className="mx-auto h-px max-w-7xl bg-gradient-to-r from-transparent via-line to-transparent" />;
}

function Footer({ data }: { data: EngineExport }) {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto grid max-w-7xl gap-6 px-4 py-10 text-xs text-muted sm:px-6 md:grid-cols-[1.5fr_1fr]">
        <p className="leading-relaxed">
          Consensus Engine produces forecasts, not wagers. All agent trading uses simulated credits: there is no real money, no deposits, no user betting and no payouts anywhere in the system. External
          prices are read-only public data from Polymarket and Kalshi; no account, order or wallet is ever used.
        </p>
        <div className="space-y-1 font-mono md:text-right">
          <div>
            {data.config.models.length} models . {data.config.personas.length} personas . LMSR b {data.config.market.liquidity_b.toLocaleString()} . Kelly x{data.config.market.kelly_fraction}
          </div>
          <div>leakage policy: {data.config.leakage_policy} . budget cap ${data.config.budget.max_usd_per_run.toFixed(2)}/run</div>
        </div>
      </div>
    </footer>
  );
}

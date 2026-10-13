import { useEffect, useRef, useState } from "react";
import type { EngineExport, Question } from "../lib/types";
import { pct, signed, utcStamp } from "../lib/format";
import { PriceChart, type Reference } from "./charts/PriceChart";
import { BeliefHistogram, BeliefPaths } from "./charts/BeliefCharts";
import { Card, CardTitle, Section, Stat, Tag } from "./ui";

export function Replay({ data, questions, questionId, runId, onQuestion, onRun }: { data: EngineExport; questions: Question[]; questionId: string; runId: string; onQuestion: (id: string) => void; onRun: (id: string) => void }) {
  const run = data.runs[runId];
  const question = questions.find((q) => q.id === questionId)!;
  const [revealed, setRevealed] = useState(run.price_path.length);
  const [playing, setPlaying] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    setRevealed(run.price_path.length);
    setPlaying(false);
  }, [run]);

  useEffect(() => {
    if (!playing) return;
    const n = run.price_path.length - 1;
    const stepMs = Math.max(25, 5200 / Math.max(n, 1));
    timer.current = window.setInterval(() => {
      setRevealed((r) => {
        if (r >= n) {
          setPlaying(false);
          return n;
        }
        return r + 1;
      });
    }, stepMs);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [playing, run]);

  const comparison = data.comparisons.find((c) => c.run_id === run.id);
  const references: Reference[] = (comparison?.externals ?? [])
    .filter((e) => e.probability != null)
    .map((e) => ({ label: e.source === "polymarket" ? "Polymarket" : "Kalshi", value: e.probability as number, color: e.source === "polymarket" ? "var(--color-poly)" : "var(--color-kalshi)" }));
  const shown = Math.min(revealed, run.price_path.length - 1);
  const live = run.provider !== "mock";

  return (
    <Section
      id="replay"
      kicker="01 / Simulation replay"
      title="Watch the market find its price"
      intro={
        <>
          Round 0 is blind: every agent forecasts alone. In trading rounds agents see the price and their bankroll, return a belief, and the engine converts the gap between belief and price into a
          fractional-Kelly trade against the LMSR market maker (liquidity b = {run.b.toLocaleString()}).
        </>
      }
    >
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-xs text-muted">
          Question
          <select value={questionId} onChange={(e) => onQuestion(e.target.value)} className="max-w-[min(70vw,420px)]">
            {questions
              .filter((q) => q.run_ids.length)
              .map((q) => (
                <option key={q.id} value={q.id}>
                  {q.text.length > 70 ? `${q.text.slice(0, 70)}...` : q.text}
                </option>
              ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-muted">
          Run
          <select value={runId} onChange={(e) => onRun(e.target.value)}>
            {question.run_ids.map((id) => (
              <option key={id} value={id}>
                {data.runs[id].mode === "market_informed" ? "market-informed" : "independent"} . {utcStamp(data.runs[id].finished_at)}
              </option>
            ))}
          </select>
        </label>
        <button
          onClick={() => {
            if (revealed >= run.price_path.length - 1) setRevealed(0);
            setPlaying((p) => !p);
          }}
          className="rounded-lg border border-engine/60 bg-engine/10 px-3 py-1.5 text-xs font-semibold text-engine transition hover:bg-engine/20"
        >
          {playing ? "Pause" : revealed >= run.price_path.length - 1 ? "Replay trades" : "Resume"}
        </button>
        <Tag tone={live ? "good" : "warn"}>{live ? `live . ${run.provider}` : "mock provider"}</Tag>
        <Tag tone={run.mode === "market_informed" ? "engine" : "muted"}>{run.mode === "market_informed" ? "market-informed" : "independent"}</Tag>
      </div>

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Market price now" value={pct(run.price_path[shown])} sub={`after ${shown} of ${run.trades.length} trades`} accent="var(--color-engine)" />
        <Stat label="Blind round-0 average" value={pct(run.blind_average)} sub="independent, no price shown" />
        <Stat label="Reputation-weighted" value={pct(run.reputation_weighted_average)} sub="final beliefs x reputation" />
        <Stat label="Price minus blind" value={signed(run.final_price - (run.blind_average ?? run.final_price))} sub={`${run.n_agents} agents . ${run.llm_calls} LLM calls`} />
      </div>

      <Card>
        <CardTitle note={references.length ? "horizontal lines: linked public markets" : "no linked public markets for this question"}>Engine price after every trade</CardTitle>
        <PriceChart run={run} revealed={revealed} references={references} />
      </Card>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle note="hover a line to inspect an agent">Belief paths by round</CardTitle>
          <BeliefPaths run={run} />
        </Card>
        <Card>
          <CardTitle note="count of agents per 10% bucket">Did trading pull beliefs together?</CardTitle>
          <BeliefHistogram run={run} />
        </Card>
      </div>
    </Section>
  );
}

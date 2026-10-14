import Silk from "../components/reactbits/Silk";
import SpotlightCard from "../components/reactbits/SpotlightCard";
import StarBorder from "../components/reactbits/StarBorder";
import { Page, Tag } from "../components/ui";
import { useData } from "../lib/data";
import { navigate, useTitle } from "../lib/router";

const STEPS = [
  ["Register", "A binary question with resolution criteria and a future date. Forecasts are timestamped and append-only, so the record cannot be backfilled."],
  ["Blind round", "Every agent forecasts alone: no price, no other agents. These independent beliefs are stored and protect against herding."],
  ["Trading rounds", "Agents see the price, the recent path and their own bankroll, then return a belief p, a confidence level and a short rationale. That is all a model produces."],
  ["Deterministic trades", "The engine sizes each trade with fractional Kelly from p, the price and the bankroll, capped at the agent's own belief, and executes it against an LMSR market maker."],
  ["Consensus", "Out come the final market price, the reputation-weighted average of final beliefs and the blind average, plus every rationale."],
  ["Resolution", "When the question resolves, positions settle into bankrolls, every forecast is scored (Brier, log loss) and reputations update. Good forecasters gain capital and move prices more."],
];

export function HowItWorksPage() {
  useTitle("How it works");
  const { data } = useData();
  return (
    <div>
      <header className="relative isolate overflow-hidden border-b border-line">
        <div className="absolute inset-0 -z-20 opacity-95">
          <Silk color="#1d4f9a" sheenColor="#8fbfff" speed={3} scale={1.1} noiseIntensity={1.2} rotation={0.2} />
        </div>
        <div className="absolute inset-0 -z-10 bg-gradient-to-b from-page/10 via-page/55 to-page" />
        <div className="mx-auto max-w-7xl px-4 pb-14 pt-16 sm:px-6 lg:pb-20 lg:pt-24">
          <div className="mb-5 flex flex-wrap gap-2">
            <Tag tone="engine">Synthetic prediction market</Tag>
            <Tag>Simulated credits only</Tag>
            <Tag>Forecast, not a wager</Tag>
          </div>
          <h1 className="max-w-3xl text-4xl font-semibold leading-[1.05] tracking-tight sm:text-6xl">
            A market of AI forecasters, <span className="text-engine">priced to the truth.</span>
          </h1>
          <p className="mt-6 max-w-xl text-base leading-relaxed text-ink-2">
            {data ? `${data.config.models.length} model families and ${data.config.personas.length} analyst personas` : "Several model families and analyst personas"} trade a logarithmic market scoring rule with
            fractional Kelly sizing. Every forecast is scored; agents that forecast well accumulate capital and move prices more.
          </p>
          <div className="mt-8">
            <StarBorder as="button" onClick={() => navigate("/")} color="#3987e5" backgroundColor="#0e1117" textColor="#f0efec">
              Open the terminal
            </StarBorder>
          </div>
        </div>
      </header>
      <Page>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {STEPS.map(([title, body], i) => (
            <SpotlightCard key={title} className="!rounded-2xl !p-6" spotlightColor="rgba(57, 135, 229, 0.2)" theme="dark" style={{ ["--spotlight-card-surface" as string]: "#0e1117" }}>
              <div className="font-mono text-[11px] text-engine">0{i + 1}</div>
              <h2 className="mt-2 text-base font-semibold text-ink">{title}</h2>
              <p className="mt-2 text-sm leading-relaxed text-ink-2">{body}</p>
            </SpotlightCard>
          ))}
        </div>
        <div className="mt-10 grid gap-6 lg:grid-cols-2">
          <div>
            <h2 className="text-lg font-semibold">Why the structure, not the prompt</h2>
            <p className="mt-2 text-sm leading-relaxed text-ink-2">
              A real prediction market works because money punishes wrong forecasters. A language model feels nothing when it loses fake credits, so the engine does not ask it to. Accuracy pressure is
              structural instead: every forecast is scored against the outcome, bankrolls persist across questions, and reputation comes from scored history. The model never sizes its own bet.
            </p>
          </div>
          <div>
            <h2 className="text-lg font-semibold">What it has to prove</h2>
            <p className="mt-2 text-sm leading-relaxed text-ink-2">
              The engine only matters if its probabilities beat cheap baselines: a single strong model asked directly, a plain average of models, and the public Polymarket or Kalshi price where one exists.
              Questions that resolved before a model's knowledge cutoff are excluded for that model, so backtests cannot leak the answer.
            </p>
          </div>
        </div>
      </Page>
    </div>
  );
}

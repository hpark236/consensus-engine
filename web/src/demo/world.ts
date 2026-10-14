// DEMO ONLY. Builds the scripted world the demo site renders: the seed snapshot's questions,
// config and venue quotes, plus scripted runs, resolved questions and a track record.
import seed from "./seed.json";
import { scriptRun, hash } from "./script";
import { fold } from "../lib/runstate";
import type { Bucket, EngineEvent, EngineExport, Participant, Question, Run, Venue } from "../lib/types";

const DAY = 86_400_000;

// Resolved demo questions so the track record, calibration and reputation have something to
// show. Outcomes are scripted; this is the Wizard-of-Oz site.
const RESOLVED: { id: string; text: string; criteria: string; daysAgo: number; outcome: boolean; truth: number }[] = [
  { id: "demo-cpi-aug-above-28", text: "Will US CPI YoY for August 2026 print above 2.8%?", criteria: "BLS headline CPI-U YoY for August 2026 strictly above 2.8%.", daysAgo: 33, outcome: false, truth: 0.34 },
  { id: "demo-nvda-q2-rev-beat", text: "Will NVIDIA beat consensus revenue for fiscal Q2 2027?", criteria: "Reported revenue strictly above LSEG consensus at release.", daysAgo: 48, outcome: true, truth: 0.81 },
  { id: "demo-ecb-sep-cut", text: "Will the ECB cut its deposit rate at the September 2026 meeting?", criteria: "ECB announces a deposit facility rate cut on the September meeting date.", daysAgo: 35, outcome: false, truth: 0.22 },
  { id: "demo-boj-jul-hike", text: "Will the Bank of Japan raise its policy rate in July 2026?", criteria: "BoJ announces a policy rate increase at the July meeting.", daysAgo: 80, outcome: true, truth: 0.58 },
  { id: "demo-nfp-sep-above-150k", text: "Will US nonfarm payrolls for September 2026 exceed 150k?", criteria: "BLS first print of September payrolls strictly above 150,000.", daysAgo: 10, outcome: false, truth: 0.41 },
  { id: "demo-tsla-q3-deliveries", text: "Will Tesla report Q3 2026 deliveries above 470k?", criteria: "Tesla's Q3 2026 delivery release reports strictly more than 470,000 vehicles.", daysAgo: 12, outcome: true, truth: 0.63 },
  { id: "demo-uk-cpi-aug-below-3", text: "Will UK CPI for August 2026 come in below 3.0%?", criteria: "ONS headline CPI annual rate for August 2026 strictly below 3.0%.", daysAgo: 28, outcome: true, truth: 0.7 },
  { id: "demo-aapl-event-sept", text: "Will Apple announce a foldable iPhone at its September 2026 event?", criteria: "Apple announces a foldable iPhone during its September 2026 keynote.", daysAgo: 36, outcome: false, truth: 0.12 },
];

// More scripted history so calibration has enough points to read.
const EXTRA = [
  "Will Brent crude settle above $85 on the last trading day of August 2026?",
  "Will the US 10-year Treasury yield close above 4.5% on 30 September 2026?",
  "Will Microsoft report Azure growth above 30% for its fiscal Q4 2026?",
  "Will euro-area flash HICP for September 2026 come in at or below 2.0%?",
  "Will Bitcoin trade above $120,000 at 00:00 UTC on 1 October 2026?",
  "Will the Reserve Bank of Australia hold rates in September 2026?",
  "Will Amazon announce a stock split before 30 September 2026?",
  "Will US initial jobless claims exceed 260k in any week of September 2026?",
  "Will Gold close above $3,000/oz on 15 September 2026?",
  "Will Meta report Q2 2026 revenue above consensus?",
  "Will the S&P 500 close August 2026 higher than it opened the month?",
  "Will China's official manufacturing PMI for August 2026 print above 50?",
  "Will the Bank of Canada cut rates in September 2026?",
  "Will US retail sales for August 2026 rise month over month?",
  "Will Netflix report more than 5 million net subscriber additions for Q2 2026?",
  "Will the yen trade stronger than 140 per dollar on 30 September 2026?",
].map((text, i) => {
  const h = hash(text);
  const truth = 0.08 + (h % 85) / 100;
  return { id: `demo-hist-${i + 1}`, text, criteria: "Resolves on the official published figure or closing price named in the question.", daysAgo: 14 + (h % 70), outcome: ((h >>> 8) % 1000) / 1000 < truth, truth };
});
RESOLVED.push(...EXTRA);

const OPEN_TRUTH: Record<string, number> = { "pltr-q3-2026-eps-beat": 0.64, "fed-oct-2026-hold": 0.86, "polymarket-5170727": 0.06 };

const s = seed as unknown as EngineExport;

export function truthFor(questionId: string): number {
  return OPEN_TRUTH[questionId] ?? 0.25 + (hash(questionId) % 50) / 100;
}

export function participantsFor(world: EngineExport, ids?: string[]): Participant[] {
  const all = world.agents;
  return (ids ? all.filter((a) => ids.includes(a.id)) : all).map((a) => ({ agent_id: a.id, model: a.model, persona: a.persona, bankroll: a.bankroll, reputation: a.reputation, leakage_flag: false }));
}

export function externalsFor(world: EngineExport, q: Question) {
  return q.external_refs
    .map((ref) => {
      const m = world.external_markets[`${ref.source}:${ref.market_id}`];
      const last = m?.quotes[m.quotes.length - 1];
      return last?.p != null ? { source: ref.source as Venue, market_id: ref.market_id, probability: last.p, liquidity_usd: last.liquidity_usd, open_interest: last.open_interest } : null;
    })
    .filter((x): x is NonNullable<typeof x> => x != null);
}

/** Turn a finished event stream into a stored-run record (what the engine would save). */
export function runFromEvents(events: EngineEvent[], provider = "openrouter"): Run {
  const st = fold(events);
  const start = events.find((e) => e.type === "run_started")!;
  const end = st.finished!;
  const forecasts = events.flatMap((e) =>
    e.type === "forecast"
      ? [{ agent_id: e.agent_id, model: e.model, persona: e.persona, round: e.round, p: e.p, confidence: e.confidence, rationale: e.rationale, market_price_seen: e.market_price_seen, leakage_flag: false, reasoning: e.reasoning, cost_usd: e.cost_usd, created_at: e.t }]
      : [],
  );
  const trades = events.flatMap((e) =>
    e.type === "trade"
      ? [{ agent_id: e.agent_id, round: e.round, side: e.side, shares: e.shares, cost: e.cost, price_before: e.price_before, price_after: e.price_after, belief: e.belief, bankroll_before: e.bankroll_before, full_kelly: e.full_kelly, stake: e.stake, capped_at_belief: e.capped_at_belief, created_at: e.t }]
      : [],
  );
  return {
    id: st.runId!,
    question_id: st.questionId!,
    provider,
    mode: st.mode,
    status: end.status,
    error: end.error,
    started_at: start.t,
    finished_at: end.t,
    b: st.b,
    final_price: end.final_price,
    blind_average: end.blind_average,
    reputation_weighted_average: end.reputation_weighted_average,
    n_agents: st.order.length,
    excluded_agents: [],
    cost_usd: end.spent_usd,
    llm_calls: end.llm_calls,
    cached_calls: 0,
    rounds: st.rounds,
    kelly_fraction: st.kelly,
    budget_usd: st.budget,
    failures: [],
    price_path: st.pricePath,
    positions: st.order
      .map((id) => st.agents[id])
      .filter((a) => a.yes || a.no)
      .map((a) => ({ agent_id: a.id, yes_shares: a.yes, no_shares: a.no, cost_paid: a.costPaid, settled: false, payout: null })),
    forecasts,
    trades,
  };
}

const brier = (p: number, o: boolean) => (p - (o ? 1 : 0)) ** 2;
const logLoss = (p: number, o: boolean) => -Math.log(o ? p : 1 - p);

function buckets(rows: { p: number; o: boolean }[]): Bucket[] {
  return Array.from({ length: 5 }, (_, i) => {
    const lo = i / 5;
    const hi = lo + 0.2;
    const xs = rows.filter((r) => r.p >= lo && (i === 4 ? r.p <= hi : r.p < hi));
    return {
      lower: lo,
      upper: hi,
      count: xs.length,
      mean_p: xs.length ? xs.reduce((a, r) => a + r.p, 0) / xs.length : null,
      observed_freq: xs.length ? xs.filter((r) => r.o).length / xs.length : null,
    };
  });
}

/** Rebuild everything derived from runs: agents, comparisons, track record. */
export function recompute(world: EngineExport) {
  const initial = world.config.market.initial_bankroll;
  const bank = new Map(world.agents.map((a) => [a.id, initial]));
  const skill = new Map<string, number[]>();
  const runScores: EngineExport["track_record"]["run_scores"] = [];
  const extScores: EngineExport["track_record"]["external_scores"] = [];
  const runs = Object.values(world.runs).sort((a, b) => a.started_at.localeCompare(b.started_at));
  for (const run of runs) {
    for (const t of run.trades) bank.set(t.agent_id, (bank.get(t.agent_id) ?? initial) - t.cost);
    const q = world.questions.find((x) => x.id === run.question_id);
    if (!q?.resolution) continue;
    const o = q.resolution.outcome;
    for (const pos of run.positions) {
      const payout = o ? pos.yes_shares : pos.no_shares;
      pos.settled = true;
      pos.payout = payout;
      bank.set(pos.agent_id, (bank.get(pos.agent_id) ?? initial) + payout);
    }
    const finals = new Map<string, number>();
    for (const f of run.forecasts) finals.set(f.agent_id, f.p);
    for (const [id, p] of finals) skill.set(id, [...(skill.get(id) ?? []), 0.25 - brier(p, o)]);
    const finalPs = [...finals.values()];
    const single = run.forecasts.find((f) => f.round === 0 && f.persona === "statistician")?.p ?? null;
    for (const [source, p] of [
      ["market", run.final_price],
      ["reputation_weighted", run.reputation_weighted_average],
      ["blind_average", run.blind_average],
      ["model_average", finalPs.length ? finalPs.reduce((a, b) => a + b, 0) / finalPs.length : null],
      ["single_model", single],
    ] as const)
      if (p != null) runScores.push({ question_id: q.id, source, mode: run.mode, p, outcome: o, brier: brier(p, o), log_loss: logLoss(p, o) });
  }
  world.agents = world.agents.map((a) => {
    const xs = skill.get(a.id) ?? [];
    const shrunk = xs.length ? xs.reduce((s, x) => s + x, 0) / (xs.length + 3) : 0;
    return { ...a, bankroll: Math.round((bank.get(a.id) ?? initial) * 100) / 100, reputation: Math.round(Math.exp(3 * shrunk) * 1000) / 1000 };
  });

  // resolved demo questions get a scripted venue quote so the baseline row is populated
  for (const r of RESOLVED) {
    const p = Math.min(0.97, Math.max(0.03, r.truth + ((hash(r.id) % 13) - 6) / 100));
    extScores.push({ question_id: r.id, source: hash(r.id) % 2 ? "kalshi" : "polymarket", p, outcome: r.outcome, brier: brier(p, r.outcome), log_loss: logLoss(p, r.outcome) });
  }
  const resolvedIds = new Set(world.questions.filter((q) => q.resolution).map((q) => q.id));
  world.track_record = {
    n_resolved: resolvedIds.size,
    run_scores: runScores,
    external_scores: extScores.filter((x) => resolvedIds.has(x.question_id)),
    calibration: Object.fromEntries(
      (["market", "reputation_weighted", "blind_average"] as const).map((src) => [src, buckets(runScores.filter((r) => r.source === src).map((r) => ({ p: r.p, o: r.outcome })))]),
    ),
  };

  world.comparisons = [];
  for (const q of world.questions) {
    const ext = externalsFor(world, q);
    if (!ext.length) continue;
    for (const runId of q.run_ids) {
      const run = world.runs[runId];
      const md = world.config.marketdata;
      const externals = ext.map((x) => {
        const deep = x.liquidity_usd != null ? x.liquidity_usd >= md.deep_liquidity_usd : x.open_interest != null ? x.open_interest >= md.deep_open_interest : null;
        const div = run.final_price - x.probability;
        const flagged = Math.abs(div) >= md.divergence_flag;
        return {
          source: x.source,
          market_id: x.market_id,
          title: world.external_markets[`${x.source}:${x.market_id}`]?.title ?? "",
          probability: x.probability,
          quote_at: run.finished_at,
          stale: false,
          liquidity_usd: x.liquidity_usd,
          open_interest: x.open_interest,
          depth: (deep == null ? "unknown" : deep ? "deep" : "thin") as "deep" | "thin" | "unknown",
          divergence: div,
          flag: flagged ? (deep ? "engine diverges from a deep market: the engine is more likely wrong" : "engine diverges from a thin market: possible edge") : null,
        };
      });
      const poly = externals.find((x) => x.source === "polymarket")?.probability;
      const kal = externals.find((x) => x.source === "kalshi")?.probability;
      world.comparisons.push({
        question_id: q.id,
        mode: run.mode,
        run_id: run.id,
        engine_price: run.final_price,
        reputation_weighted: run.reputation_weighted_average,
        blind_average: run.blind_average,
        venue_divergence: poly != null && kal != null ? poly - kal : null,
        externals,
      });
    }
  }
}

export function scriptedRun(world: EngineExport, q: Question, opts: { runId: string; start: Date; rounds?: number; b?: number; kelly?: number; budget?: number; agentIds?: string[]; mode?: "independent" | "market_informed"; truth?: number }) {
  const cfg = world.config;
  return scriptRun({
    runId: opts.runId,
    questionId: q.id,
    questionText: q.text,
    truth: opts.truth ?? truthFor(q.id),
    participants: participantsFor(world, opts.agentIds),
    models: cfg.models,
    rounds: opts.rounds ?? cfg.simulation.rounds,
    b: opts.b ?? cfg.market.liquidity_b,
    kelly: opts.kelly ?? cfg.market.kelly_fraction,
    budget: opts.budget ?? cfg.budget.max_usd_per_run,
    minStake: cfg.market.min_stake,
    mode: opts.mode ?? "independent",
    external: externalsFor(world, q),
    start: opts.start,
    seed: hash(opts.runId),
  });
}

export function buildWorld(now = new Date()): EngineExport {
  const world: EngineExport = JSON.parse(JSON.stringify(s));
  world.provenance = "live";
  world.providers = ["openrouter"];
  world.source_db = "consensus.sqlite";
  world.generated_at = now.toISOString();
  world.agents = world.agents.map((a) => ({ ...a, bankroll: world.config.market.initial_bankroll, reputation: 1 }));
  world.runs = {};
  world.questions = world.questions.map((q) => ({ ...q, run_ids: [] }));

  const add = (q: Question, runId: string, start: Date, extra: Parameters<typeof scriptedRun>[2] = { runId, start }) => {
    const steps = scriptedRun(world, q, { ...extra, runId, start });
    const run = runFromEvents(steps.map((x) => x.event));
    world.runs[run.id] = run;
    q.run_ids.push(run.id);
    recompute(world); // carry bankrolls forward so the next run trades against real cash
  };

  for (const r of [...RESOLVED].sort((a, b) => b.daysAgo - a.daysAgo)) {
    const resolves = new Date(now.getTime() - r.daysAgo * DAY);
    const q: Question = {
      id: r.id,
      text: r.text,
      resolution_criteria: r.criteria,
      context: "",
      resolves_at: resolves.toISOString().slice(0, 10),
      created_at: new Date(resolves.getTime() - 20 * DAY).toISOString(),
      resolution: { outcome: r.outcome, resolved_at: resolves.toISOString() },
      external_refs: [],
      run_ids: [],
    };
    world.questions.unshift(q);
    add(q, `demo${hash(r.id).toString(16)}`, new Date(resolves.getTime() - 9 * DAY), { runId: "", start: new Date(), truth: r.truth });
  }
  for (const q of world.questions.filter((x) => !x.resolution)) {
    add(q, `demo${hash(q.id).toString(16)}a`, new Date(now.getTime() - 2 * DAY));
    if (q.external_refs.length) add(q, `demo${hash(q.id).toString(16)}b`, new Date(now.getTime() - 1 * DAY), { runId: "", start: new Date(), mode: "market_informed" });
  }
  recompute(world);
  world.engine = {
    provider: "openrouter",
    provider_problem: null,
    active_run: null,
    spent_last_24h_usd: 0,
    daily_budget_usd: 10,
    roster: world.agents.map((a) => a.id),
  };
  return world;
}

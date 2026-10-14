import type {
  EngineEvent,
  EngineExport,
  ForecastEvent,
  HoldEvent,
  Mode,
  Run,
  RunFinishedEvent,
  SnapshotEvent,
  TradeEvent,
} from "./types";

// The terminal is a fold over run events. Live runs feed it from the engine stream; stored
// runs are converted back into the same events (eventsFromRun) so replay uses one code path.

export interface AgentLive {
  id: string;
  model: string;
  persona: string;
  reputation: number;
  leakage: boolean;
  bankrollStart: number | null;
  bankroll: number | null;
  yes: number;
  no: number;
  costPaid: number;
  beliefs: Record<number, number>;
  forecasts: ForecastEvent[];
  trades: TradeEvent[];
  holds: HoldEvent[];
  failures: { round: number; error: string }[];
  thinking: boolean;
}

export interface TerminalState {
  runId: string | null;
  questionId: string | null;
  questionText: string;
  mode: Mode;
  rounds: number;
  b: number;
  kelly: number | null;
  budget: number | null;
  status: "idle" | "running" | "finished" | "error";
  round: number | null;
  price: number;
  pricePath: number[];
  pathRounds: number[];
  agents: Record<string, AgentLive>;
  order: string[];
  log: EngineEvent[];
  spent: number;
  calls: number;
  finished: RunFinishedEvent | null;
  error: string | null;
  external: SnapshotEvent["quotes"];
  excluded: string[];
}

export const emptyTerminal: TerminalState = {
  runId: null,
  questionId: null,
  questionText: "",
  mode: "independent",
  rounds: 0,
  b: 0,
  kelly: null,
  budget: null,
  status: "idle",
  round: null,
  price: 0.5,
  pricePath: [],
  pathRounds: [],
  agents: {},
  order: [],
  log: [],
  spent: 0,
  calls: 0,
  finished: null,
  error: null,
  external: [],
  excluded: [],
};

function patchAgent(s: TerminalState, id: string, fn: (a: AgentLive) => AgentLive): TerminalState {
  const a = s.agents[id];
  if (!a) return s;
  return { ...s, agents: { ...s.agents, [id]: fn(a) } };
}

export function reduce(s: TerminalState, e: EngineEvent): TerminalState {
  const next: TerminalState = { ...s, log: [...s.log, e] };
  switch (e.type) {
    case "run_started": {
      const agents: Record<string, AgentLive> = {};
      for (const p of e.participants) {
        agents[p.agent_id] = {
          id: p.agent_id,
          model: p.model,
          persona: p.persona,
          reputation: p.reputation,
          leakage: p.leakage_flag,
          bankrollStart: Number.isFinite(p.bankroll) ? p.bankroll : null,
          bankroll: Number.isFinite(p.bankroll) ? p.bankroll : null,
          yes: 0,
          no: 0,
          costPaid: 0,
          beliefs: {},
          forecasts: [],
          trades: [],
          holds: [],
          failures: [],
          thinking: false,
        };
      }
      return {
        ...emptyTerminal,
        external: s.runId === e.run_id ? s.external : [],
        log: next.log,
        runId: e.run_id,
        questionId: e.question_id,
        questionText: e.question_text,
        mode: e.mode,
        rounds: e.rounds,
        b: e.b,
        kelly: e.kelly_fraction,
        budget: e.budget_usd,
        status: "running",
        price: e.price,
        pricePath: [e.price],
        pathRounds: [0],
        agents,
        order: e.participants.map((p) => p.agent_id),
        excluded: e.excluded,
      };
    }
    case "snapshot":
      return { ...next, runId: next.runId ?? e.run_id, external: e.quotes.length ? e.quotes : next.external };
    case "round_started": {
      const agents = { ...next.agents };
      for (const id of next.order) agents[id] = { ...agents[id], thinking: true };
      return { ...next, round: e.round, agents };
    }
    case "forecast": {
      const r = patchAgent(next, e.agent_id, (a) => ({ ...a, thinking: false, beliefs: { ...a.beliefs, [e.round]: e.p }, forecasts: [...a.forecasts, e] }));
      return { ...r, spent: e.spent_usd, calls: r.calls + e.attempts };
    }
    case "agent_failed":
      return patchAgent(next, e.agent_id, (a) => ({ ...a, thinking: false, failures: [...a.failures, { round: e.round, error: e.error }] }));
    case "trade": {
      const r = patchAgent(next, e.agent_id, (a) => ({
        ...a,
        bankroll: e.bankroll_after ?? (a.bankroll != null ? a.bankroll - e.cost : null),
        yes: a.yes + (e.side === "YES" ? e.shares : 0),
        no: a.no + (e.side === "NO" ? e.shares : 0),
        costPaid: a.costPaid + e.cost,
        trades: [...a.trades, e],
      }));
      return { ...r, price: e.price_after, pricePath: [...r.pricePath, e.price_after], pathRounds: [...r.pathRounds, e.round] };
    }
    case "hold":
      return patchAgent(next, e.agent_id, (a) => ({ ...a, holds: [...a.holds, e] }));
    case "round_finished": {
      const agents = { ...next.agents };
      for (const id of next.order) if (agents[id].thinking) agents[id] = { ...agents[id], thinking: false };
      return { ...next, agents, spent: e.spent_usd };
    }
    case "run_finished": {
      const agents = { ...next.agents };
      for (const id of next.order) agents[id] = { ...agents[id], thinking: false };
      return { ...next, agents, status: "finished", finished: e, price: e.final_price, spent: e.spent_usd, calls: e.llm_calls };
    }
    case "run_error":
      return { ...next, status: "error", error: e.error };
  }
}

export const fold = (events: EngineEvent[]) => events.reduce(reduce, emptyTerminal);

// ------------------------------------------------------------------ derived numbers

export function latestBelief(a: AgentLive): number | null {
  const rounds = Object.keys(a.beliefs).map(Number);
  return rounds.length ? a.beliefs[Math.max(...rounds)] : null;
}

export function consensus(s: TerminalState) {
  const agents = s.order.map((id) => s.agents[id]);
  const blind = agents.map((a) => a.beliefs[0]).filter((x): x is number => x != null);
  const latest = agents.map((a) => ({ p: latestBelief(a), w: a.reputation })).filter((x): x is { p: number; w: number } => x.p != null);
  const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
  const m = mean(latest.map((x) => x.p));
  const wsum = latest.reduce((acc, x) => acc + x.w, 0);
  const sd = m == null ? null : Math.sqrt(mean(latest.map((x) => (x.p - m) ** 2)) ?? 0);
  return {
    blind: mean(blind),
    meanBelief: m,
    repWeighted: wsum ? latest.reduce((acc, x) => acc + x.p * x.w, 0) / wsum : null,
    dispersion: sd,
    above: latest.filter((x) => x.p > s.price).length,
    below: latest.filter((x) => x.p < s.price).length,
    reported: latest.length,
  };
}

/** Mark-to-market value of a position at YES price q (credits). */
export const positionValue = (a: AgentLive, q: number) => a.yes * q + a.no * (1 - q);

// ------------------------------------------------------------------ stored run -> events

/** Rebuild the event stream of a stored run so the terminal can replay it. */
export function eventsFromRun(run: Run, data: EngineExport): EngineEvent[] {
  const t = run.started_at;
  const base = { run_id: run.id, t };
  const question = data.questions.find((q) => q.id === run.question_id);
  const ids = [...new Set(run.forecasts.map((f) => f.agent_id))].sort();
  const firstTrade = new Map<string, number | null>();
  for (const tr of run.trades) if (!firstTrade.has(tr.agent_id)) firstTrade.set(tr.agent_id, tr.bankroll_before);
  const rep = new Map(data.agents.map((a) => [a.id, a.reputation]));
  const rounds = run.rounds ?? Math.max(0, ...run.forecasts.map((f) => f.round));
  const events: EngineEvent[] = [];
  events.push({
    ...base,
    type: "run_started",
    question_id: run.question_id,
    question_text: question?.text ?? run.question_id,
    mode: run.mode,
    rounds,
    b: run.b,
    kelly_fraction: run.kelly_fraction ?? data.config.market.kelly_fraction,
    budget_usd: run.budget_usd ?? data.config.budget.max_usd_per_run,
    price: run.price_path[0] ?? 0.5,
    participants: ids.map((id) => {
      const f = run.forecasts.find((x) => x.agent_id === id)!;
      return { agent_id: id, model: f.model, persona: f.persona, bankroll: firstTrade.get(id) ?? NaN, reputation: rep.get(id) ?? 1, leakage_flag: f.leakage_flag };
    }),
    excluded: run.excluded_agents,
    external: [],
  });
  const cmp = data.comparisons.find((c) => c.run_id === run.id);
  if (cmp?.externals.length) {
    events.push({
      ...base,
      type: "snapshot",
      phase: "run_start",
      quotes: cmp.externals.map((x) => ({ source: x.source, market_id: x.market_id, probability: x.probability, liquidity_usd: x.liquidity_usd, open_interest: x.open_interest, t: x.quote_at ?? t })),
      errors: [],
    });
  }
  let spent = 0;
  let price = run.price_path[0] ?? 0.5;
  const prev = new Map<string, number>();
  for (let r = 0; r <= rounds; r++) {
    const fs = run.forecasts.filter((f) => f.round === r).sort((a, b) => (a.created_at ?? "").localeCompare(b.created_at ?? "") || a.agent_id.localeCompare(b.agent_id));
    const trades = run.trades.filter((x) => x.round === r);
    if (!fs.length && !trades.length) continue;
    events.push({ ...base, type: "round_started", round: r, price: r === 0 ? null : price });
    for (const f of fs) {
      spent += f.cost_usd ?? 0;
      events.push({
        ...base,
        t: f.created_at ?? t,
        type: "forecast",
        agent_id: f.agent_id,
        model: f.model,
        persona: f.persona,
        round: r,
        p: f.p,
        previous_p: prev.get(f.agent_id) ?? null,
        confidence: f.confidence,
        rationale: f.rationale,
        reasoning: f.reasoning ?? null,
        market_price_seen: f.market_price_seen,
        cost_usd: f.cost_usd ?? 0,
        cached: false,
        attempts: 1,
        input_tokens: 0,
        output_tokens: 0,
        spent_usd: spent,
      });
      prev.set(f.agent_id, f.p);
    }
    for (const f of run.failures.filter((x) => x.round === r)) events.push({ ...base, type: "agent_failed", agent_id: f.agent_id, round: r, error: f.error });
    const traded = new Set<string>();
    for (const x of trades) {
      traded.add(x.agent_id);
      events.push({
        ...base,
        t: x.created_at ?? t,
        type: "trade",
        agent_id: x.agent_id,
        round: r,
        side: x.side,
        shares: x.shares,
        cost: x.cost,
        price_before: x.price_before,
        price_after: x.price_after,
        belief: x.belief,
        bankroll_before: x.bankroll_before,
        bankroll_after: x.bankroll_before != null ? x.bankroll_before - x.cost : null,
        full_kelly: x.full_kelly,
        stake: x.stake,
        capped_at_belief: x.capped_at_belief,
        kelly_fraction: run.kelly_fraction,
      });
      price = x.price_after;
    }
    if (r > 0)
      for (const f of fs)
        if (!traded.has(f.agent_id))
          events.push({ ...base, type: "hold", agent_id: f.agent_id, round: r, belief: f.p, price, bankroll: NaN, reason: "no trade (edge too small or no cash)" });
    events.push({ ...base, type: "round_finished", round: r, price: r === 0 ? null : price, spent_usd: spent, n_trades: trades.length });
  }
  events.push({
    ...base,
    t: run.finished_at,
    type: "run_finished",
    status: run.status as RunFinishedEvent["status"],
    error: run.error,
    final_price: run.final_price,
    blind_average: run.blind_average,
    reputation_weighted_average: run.reputation_weighted_average,
    spent_usd: run.cost_usd,
    llm_calls: run.llm_calls,
    cached_calls: run.cached_calls ?? 0,
    n_trades: run.trades.length,
    n_failures: run.failures.length,
  });
  return events.map((e, i) => ({ ...e, seq: i }));
}

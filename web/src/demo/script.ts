// DEMO ONLY. Scripted agents for the Wizard-of-Oz site: no model is called. Beliefs are drawn
// around a hidden "truth", reasoning text is templated per persona, and trades use the real
// LMSR + Kelly port so the market mechanics on screen are genuine.
export const DEMO_SENTINEL = "consensus-engine-demo-build";

import { applyTrade, costToBuy, logit, priceYes, sharesForCost, sharesToReach, type MarketState, type Side } from "../lib/market";
import type { EngineEvent, ForecastEvent, ModelInfo, Participant, Venue } from "../lib/types";

export function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function hash(s: string) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

const sigmoid = (x: number) => 1 / (1 + Math.exp(-x));
const clip = (p: number) => Math.min(Math.max(p, 0.01), 0.99);
const gauss = (r: () => number) => Math.sqrt(-2 * Math.log(Math.max(r(), 1e-12))) * Math.cos(2 * Math.PI * r());
const pick = <T>(r: () => number, xs: T[]) => xs[Math.floor(r() * xs.length)];
const pc = (p: number) => `${Math.round(p * 100)}%`;

// persona: bias in logit space, herding weight toward price, belief noise
const PERSONA: Record<string, { bias: number; herd: number; noise: number }> = {
  statistician: { bias: 0, herd: 0.25, noise: 0.35 },
  contrarian: { bias: 0, herd: -0.2, noise: 0.55 },
  fundamentals: { bias: 0.1, herd: 0.15, noise: 0.4 },
  macro: { bias: -0.1, herd: 0.2, noise: 0.45 },
  news_trader: { bias: 0.15, herd: 0.45, noise: 0.6 },
};
const MODEL_SKILL: Record<string, number> = {};
const skill = (model: string) => (MODEL_SKILL[model] ??= 0.6 + (hash(model) % 100) / 160);

function topic(text: string) {
  const t = text.replace(/^Will\s+/i, "").replace(/\?$/, "");
  return t.length > 140 ? `${t.slice(0, 138).trimEnd()}...` : t;
}

interface Ctx {
  q: string;
  p: number;
  prev: number | null;
  price: number | null;
  round: number;
  r: () => number;
}

const REASONING: Record<string, (c: Ctx) => string> = {
  statistician: (c) =>
    [
      `Start from the reference class before anything specific: ${topic(c.q)}.`,
      pick(c.r, [
        `Comparable events over the last several years resolved YES roughly ${pc(clip(c.p + (c.r() - 0.5) * 0.1))} of the time.`,
        `A rough base rate from similar setups sits near ${pc(clip(c.p + (c.r() - 0.5) * 0.12))}.`,
      ]),
      c.price == null
        ? "No market price in this round, so I anchor on the base rate and adjust only for what the context gives me."
        : `The market is at ${pc(c.price)}. ${Math.abs(c.price - c.p) < 0.05 ? "That is close to my estimate, so there is little to do." : `That is ${c.price > c.p ? "above" : "below"} what the base rate supports.`}`,
      c.prev != null ? `My previous estimate was ${pc(c.prev)}; ${Math.abs(c.prev - c.p) < 0.02 ? "nothing new justifies moving." : "I adjust partway, not all the way, to avoid overreacting."}` : "",
      `Landing at ${pc(c.p)}.`,
    ]
      .filter(Boolean)
      .join(" "),
  contrarian: (c) =>
    [
      `What would make the consensus wrong on: ${topic(c.q)}?`,
      c.price == null
        ? "Blind round: I assume the obvious narrative is already priced by most forecasters and look for what they skip."
        : `The price is ${pc(c.price)}. ${Math.abs(c.price - 0.5) < 0.03 ? "A coin-flip price usually means nobody has priced the specifics yet." : c.price > 0.5 ? "A crowded YES leaves the downside under-discussed." : "The crowd leans NO; the YES path looks under-weighted."}`,
      pick(c.r, [
        "Tail scenarios get rounded to zero in these setups, and resolution criteria often have edge cases that cut against the favourite.",
        "Agreement this tight usually reflects shared sources, not independent evidence.",
        "The most recent data point is doing too much work in everyone's estimate.",
      ]),
      `I lean against the crowd but not blindly: ${pc(c.p)}.`,
    ].join(" "),
  fundamentals: (c) =>
    [
      `Fundamentals first for: ${topic(c.q)}.`,
      pick(c.r, [
        "The underlying drivers point modestly in one direction; the question is whether the threshold in the criteria is tight or loose relative to them.",
        "Recent run-rate and guidance matter more than headlines here.",
        "The threshold in the resolution criteria is the crux; small revisions decide it.",
      ]),
      c.price != null ? `Market at ${pc(c.price)} ${Math.abs(c.price - c.p) > 0.08 ? "looks mispriced against the drivers" : "is roughly fair"}.` : "",
      `Estimate ${pc(c.p)}, ${c.p > 0.5 ? "YES slightly favoured" : "NO slightly favoured"}.`,
    ]
      .filter(Boolean)
      .join(" "),
  macro: (c) =>
    [
      `Top-down view on: ${topic(c.q)}.`,
      pick(c.r, [
        "Rates, liquidity and the policy reaction function shape the odds more than idiosyncratic detail.",
        "The macro backdrop has been stable; I do not see a regime change before resolution.",
        "Cross-asset signals are mixed, which argues for staying near the middle.",
      ]),
      c.price != null ? `Price ${pc(c.price)}; ${c.prev != null && Math.abs(c.prev - c.p) > 0.03 ? "I update toward it a little." : "no reason to chase it."}` : "",
      `Final: ${pc(c.p)}.`,
    ]
      .filter(Boolean)
      .join(" "),
  news_trader: (c) =>
    [
      `Reading the flow on: ${topic(c.q)}.`,
      c.price == null ? "Without a price I rely on the tone of recent coverage, which is the main input I trust." : `Price moved to ${pc(c.price)}; momentum ${c.prev != null && c.price > c.prev ? "is with YES" : "has cooled"}.`,
      pick(c.r, ["Headlines in the provided context skew one way.", "Nothing new in the context since the last round.", "The latest datapoint in the context changes the near-term picture."]),
      `Going with ${pc(c.p)}.`,
    ].join(" "),
};

const RATIONALE: Record<string, (c: Ctx) => string> = {
  statistician: (c) => `Base rate for the reference class near ${pc(c.p)}; adjusted modestly for context${c.price != null ? ` and a ${pc(c.price)} market` : ""}.`,
  contrarian: (c) => `Consensus looks over-confident; tail risks and criteria edge cases argue for ${pc(c.p)}.`,
  fundamentals: (c) => `Drivers point ${c.p > 0.5 ? "toward YES" : "toward NO"} but the threshold is tight; ${pc(c.p)}.`,
  macro: (c) => `Stable macro backdrop, no regime change expected before resolution; ${pc(c.p)}.`,
  news_trader: (c) => `Recent coverage and price momentum point to ${pc(c.p)}.`,
};

export interface ScriptOptions {
  runId: string;
  questionId: string;
  questionText: string;
  truth: number;
  participants: Participant[];
  models: ModelInfo[];
  rounds: number;
  b: number;
  kelly: number;
  budget: number;
  minStake: number;
  mode: "independent" | "market_informed";
  external: { source: Venue; market_id: string; probability: number; liquidity_usd: number | null; open_interest: number | null }[];
  start: Date;
  seed: number;
}

export interface Step {
  delay: number;
  event: EngineEvent;
}

/** The full scripted event stream for one run, with display delays (ms) between events. */
export function scriptRun(o: ScriptOptions): Step[] {
  const r = rng(o.seed);
  let clock = o.start.getTime();
  const steps: Step[] = [];
  const at = (delay: number) => {
    clock += delay;
    return new Date(clock).toISOString();
  };
  const base = { run_id: o.runId };
  const push = (delay: number, e: Record<string, unknown>) => steps.push({ delay, event: { ...base, t: at(delay), ...e } as EngineEvent });

  let market: MarketState = { qYes: 0, qNo: 0, b: o.b };
  const bank = new Map(o.participants.map((p) => [p.agent_id, p.bankroll]));
  const belief = new Map<string, number>();
  const price = new Map(o.models.map((m) => [m.id, m]));
  let spent = 0;
  let calls = 0;
  let nTrades = 0;
  const truthL = logit(o.truth);

  if (o.external.length) push(250, { type: "snapshot", phase: "run_start", quotes: o.external.map((x) => ({ ...x, t: new Date(clock).toISOString() })), errors: [] });
  push(300, {
    type: "run_started",
    question_id: o.questionId,
    question_text: o.questionText,
    mode: o.mode,
    rounds: o.rounds,
    b: o.b,
    kelly_fraction: o.kelly,
    budget_usd: o.budget,
    price: 0.5,
    participants: o.participants,
    excluded: [],
    external: o.mode === "market_informed" ? o.external.map((x) => ({ source: x.source, probability: x.probability })) : [],
  });

  for (let round = 0; round <= o.rounds; round++) {
    const q0 = round === 0 ? null : priceYes(market);
    push(400, { type: "round_started", round, price: q0 });
    // forecasts arrive in latency order
    const arrivals = o.participants.map((p) => ({ p, lat: 300 + r() * 1400 * (round === 0 ? 1.3 : 1) })).sort((a, b) => a.lat - b.lat);
    let last = 0;
    const roundForecasts: ForecastEvent[] = [];
    for (const { p: a, lat } of arrivals) {
      const persona = PERSONA[a.persona] ?? PERSONA.statistician;
      const prev = belief.get(a.agent_id) ?? null;
      let l: number;
      if (prev == null) l = truthL + persona.bias + (persona.noise / skill(a.model)) * gauss(r);
      else {
        let target = logit(prev);
        if (q0 != null) target += persona.herd * (logit(q0) - logit(prev));
        if (o.mode === "market_informed" && o.external.length) target += 0.25 * (logit(o.external[0].probability) - target);
        l = target + 0.12 * gauss(r) + 0.08 * (truthL - target);
      }
      const p = Math.round(clip(sigmoid(l)) * 100) / 100;
      belief.set(a.agent_id, p);
      const m = price.get(a.model);
      const inTok = 820 + Math.floor(r() * 260) + round * 60;
      const outTok = 220 + Math.floor(r() * 420);
      const cost = m ? (inTok * m.input_usd_per_mtok + outTok * m.output_usd_per_mtok) / 1e6 : 0;
      spent += cost;
      calls += 1;
      const ctx: Ctx = { q: o.questionText, p, prev, price: q0, round, r };
      const ev = {
        type: "forecast",
        agent_id: a.agent_id,
        model: a.model,
        persona: a.persona,
        round,
        p,
        previous_p: prev,
        confidence: pick(r, ["low", "medium", "medium", "high"]) as "low" | "medium" | "high",
        rationale: (RATIONALE[a.persona] ?? RATIONALE.statistician)(ctx),
        reasoning: (REASONING[a.persona] ?? REASONING.statistician)(ctx),
        market_price_seen: q0,
        cost_usd: cost,
        cached: false,
        attempts: 1,
        input_tokens: inTok,
        output_tokens: outTok,
        spent_usd: spent,
      };
      push(Math.max(40, lat - last), ev);
      last = lat;
      roundForecasts.push({ ...base, t: "", ...ev } as ForecastEvent);
    }
    if (round > 0) {
      const order = [...roundForecasts].sort(() => r() - 0.5);
      for (const f of order) {
        const bankroll = bank.get(f.agent_id) ?? 0;
        const q = priceYes(market);
        const side: Side | null = f.p > q ? "YES" : f.p < q ? "NO" : null;
        const fStar = side === "YES" ? (f.p - q) / (1 - q) : side === "NO" ? (q - f.p) / q : 0;
        const stake = Math.min(o.kelly * fStar * bankroll, bankroll);
        let shares = side ? sharesForCost(market, side, stake) : 0;
        const cap = side ? sharesToReach(market, side, f.p) : 0;
        const capped = cap < shares;
        shares = Math.min(shares, cap);
        const cost = side && shares > 0 ? costToBuy(market, side, shares) : 0;
        if (!side || shares <= 0 || cost < o.minStake || bankroll <= 0) {
          push(60, { type: "hold", agent_id: f.agent_id, round, belief: f.p, price: q, bankroll, reason: bankroll <= 0 ? "no cash left" : !side ? "belief equals the market price" : "edge too small: stake would be below the minimum" });
          continue;
        }
        market = applyTrade(market, { side, shares, cost });
        bank.set(f.agent_id, bankroll - cost);
        nTrades += 1;
        push(140 + r() * 120, {
          type: "trade",
          agent_id: f.agent_id,
          round,
          side,
          shares,
          cost,
          price_before: q,
          price_after: priceYes(market),
          belief: f.p,
          bankroll_before: bankroll,
          bankroll_after: bankroll - cost,
          full_kelly: fStar,
          stake,
          capped_at_belief: capped,
          kelly_fraction: o.kelly,
        });
      }
    }
    push(300, { type: "round_finished", round, price: round === 0 ? null : priceYes(market), spent_usd: spent, n_trades: nTrades });
  }
  const blind: number[] = [];
  steps.forEach((s) => s.event.type === "forecast" && s.event.round === 0 && blind.push(s.event.p));
  const finals = [...belief.entries()];
  const rep = new Map(o.participants.map((p) => [p.agent_id, p.reputation]));
  const wsum = finals.reduce((a, [id]) => a + (rep.get(id) ?? 1), 0);
  if (o.external.length) push(250, { type: "snapshot", phase: "run_end", quotes: o.external.map((x) => ({ ...x, t: new Date(clock).toISOString() })), errors: [] });
  push(350, {
    type: "run_finished",
    status: "completed",
    error: null,
    final_price: priceYes(market),
    blind_average: blind.reduce((a, b) => a + b, 0) / blind.length,
    reputation_weighted_average: finals.reduce((a, [id, p]) => a + p * (rep.get(id) ?? 1), 0) / wsum,
    spent_usd: spent,
    llm_calls: calls,
    cached_calls: 0,
    n_trades: nTrades,
    n_failures: 0,
  });
  return steps.map((s, i) => ({ ...s, event: { ...s.event, seq: i } }));
}

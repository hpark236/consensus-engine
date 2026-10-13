// Monte Carlo of the trading mechanism with synthetic agents (no LLM). Each trial draws a
// population of noisy forecasters around a true probability, runs a blind round plus N trading
// rounds against the LMSR with fractional Kelly sizing, and records the price after every turn.

import { applyTrade, logit, priceYes, sizeTrade, type MarketState } from "./market";

export interface MCParams {
  trueP: number;
  agents: number;
  rounds: number;
  noise: number; // std dev of agent signal in logit space
  anchoring: number; // weight agents put on the market price in trading rounds (herding)
  b: number;
  kellyFraction: number;
  bankroll: number;
  trials: number;
  seed: number;
}

export interface MCResult {
  steps: number;
  bands: { p5: number; p25: number; p50: number; p75: number; p95: number }[];
  finalPrices: number[];
  blindAverages: number[];
  singleAgent: number[];
  outcomes: boolean[];
  samplePaths: number[][];
}

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function gaussian(rand: () => number) {
  const u = Math.max(rand(), 1e-12);
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rand());
}

const clip = (p: number) => Math.min(Math.max(p, 0.01), 0.99);

function quantile(sorted: number[], q: number) {
  const i = (sorted.length - 1) * q;
  const lo = Math.floor(i);
  const hi = Math.ceil(i);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
}

export function runMonteCarlo(p: MCParams): MCResult {
  const rand = mulberry32(p.seed);
  const steps = p.agents * p.rounds;
  const columns: number[][] = Array.from({ length: steps + 1 }, () => []);
  const res: MCResult = {
    steps,
    bands: [],
    finalPrices: [],
    blindAverages: [],
    singleAgent: [],
    outcomes: [],
    samplePaths: [],
  };
  const center = logit(p.trueP);

  for (let t = 0; t < p.trials; t++) {
    // heterogeneous skill: each agent's noise scale varies 0.5x to 1.5x
    const blind = Array.from({ length: p.agents }, () => {
      const sigma = p.noise * (0.5 + rand());
      return clip(1 / (1 + Math.exp(-(center + sigma * gaussian(rand)))));
    });
    const bankroll = new Array(p.agents).fill(p.bankroll);
    let m: MarketState = { qYes: 0, qNo: 0, b: p.b };
    const path = [priceYes(m)];
    columns[0].push(path[0]);
    let step = 0;
    for (let r = 1; r <= p.rounds; r++) {
      const seen = priceYes(m);
      const order = blind.map((_, i) => i);
      for (let i = order.length - 1; i > 0; i--) {
        const j = Math.floor(rand() * (i + 1));
        [order[i], order[j]] = [order[j], order[i]];
      }
      for (const i of order) {
        const belief = clip((1 - p.anchoring) * blind[i] + p.anchoring * seen);
        const d = sizeTrade(belief, m, bankroll[i], p.kellyFraction);
        if (d) {
          m = applyTrade(m, d);
          bankroll[i] -= d.cost;
        }
        step++;
        const price = priceYes(m);
        path.push(price);
        columns[step].push(price);
      }
    }
    res.finalPrices.push(priceYes(m));
    res.blindAverages.push(blind.reduce((a, x) => a + x, 0) / blind.length);
    res.singleAgent.push(blind[0]);
    res.outcomes.push(rand() < p.trueP);
    if (t < 24) res.samplePaths.push(path);
  }

  res.bands = columns.map((col) => {
    const s = [...col].sort((a, b) => a - b);
    return {
      p5: quantile(s, 0.05),
      p25: quantile(s, 0.25),
      p50: quantile(s, 0.5),
      p75: quantile(s, 0.75),
      p95: quantile(s, 0.95),
    };
  });
  return res;
}

export const brier = (p: number, o: boolean) => (p - (o ? 1 : 0)) ** 2;
export const mean = (xs: number[]) => (xs.length ? xs.reduce((a, x) => a + x, 0) / xs.length : NaN);

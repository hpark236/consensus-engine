// TypeScript port of consensus_engine/lmsr.py and kelly.py, used by the in-browser Monte Carlo
// lab. Same formulas, same price cap at the agent's own belief.

export type Side = "YES" | "NO";

export interface MarketState {
  qYes: number;
  qNo: number;
  b: number;
}

const sigmoid = (x: number) => (x >= 0 ? 1 / (1 + Math.exp(-x)) : Math.exp(x) / (1 + Math.exp(x)));
export const logit = (p: number) => Math.log(p) - Math.log1p(-p);

export const priceYes = (m: MarketState) => sigmoid((m.qYes - m.qNo) / m.b);
const priceOf = (m: MarketState, side: Side) => (side === "YES" ? priceYes(m) : 1 - priceYes(m));

export function costToBuy(m: MarketState, side: Side, shares: number): number {
  const p = priceOf(m, side);
  return m.b * Math.log1p(p * Math.expm1(shares / m.b));
}

export function sharesForCost(m: MarketState, side: Side, budget: number): number {
  if (budget <= 0) return 0;
  const p = priceOf(m, side);
  const u = budget / m.b;
  if (u < 1) return m.b * Math.log1p(Math.expm1(u) / p);
  return m.b * (u + Math.log1p(-(1 - p) * Math.exp(-u)) - Math.log(p));
}

export function sharesToReach(m: MarketState, side: Side, targetYes: number): number {
  const shift = m.b * logit(targetYes);
  return side === "YES" ? m.qNo + shift - m.qYes : m.qYes - shift - m.qNo;
}

export interface Decision {
  side: Side;
  shares: number;
  cost: number;
}

export function sizeTrade(p: number, m: MarketState, bankroll: number, kellyFraction: number, minStake = 1): Decision | null {
  if (bankroll <= 0) return null;
  const q = priceYes(m);
  let side: Side;
  let fStar: number;
  if (p > q) {
    side = "YES";
    fStar = (p - q) / (1 - q);
  } else if (p < q) {
    side = "NO";
    fStar = (q - p) / q;
  } else return null;
  const stake = Math.min(kellyFraction * fStar * bankroll, bankroll);
  const shares = Math.min(sharesForCost(m, side, stake), sharesToReach(m, side, p));
  if (shares <= 0) return null;
  const cost = costToBuy(m, side, shares);
  if (!(cost > 0) || cost < minStake) return null;
  return { side, shares, cost };
}

export function applyTrade(m: MarketState, d: Decision): MarketState {
  return d.side === "YES" ? { ...m, qYes: m.qYes + d.shares } : { ...m, qNo: m.qNo + d.shares };
}

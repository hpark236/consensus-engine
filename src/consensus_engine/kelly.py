"""Deterministic fractional-Kelly trade sizing against an LMSR market.

The LLM supplies only a belief p. The engine decides the trade:

  * Buying YES at price q pays 1 per share if YES. Full Kelly fraction of bankroll:
        f* = (p - q) / (1 - q)            when p > q
  * Buying NO at price (1 - q) pays 1 per share if NO:
        f* = (q - p) / q                  when p < q

The stake is kelly_fraction * f* * bankroll, converted to shares through the LMSR cost
function, then capped so the trade never pushes the YES price past the agent's own p
(beyond that point the agent would be buying at prices it considers unfavourable).
Kelly is computed on the current cash bankroll only; open positions are not netted (v1).
"""

from __future__ import annotations

from dataclasses import dataclass

from consensus_engine import lmsr
from consensus_engine.models import Market, Side


@dataclass(frozen=True)
class TradeDecision:
    side: Side
    shares: float
    cost: float
    full_kelly: float  # f* before the fractional multiplier
    stake: float  # credits Kelly asked to commit
    capped_at_belief: bool  # True if the price cap, not the stake, limited the size


def full_kelly(p: float, q: float) -> tuple[Side | None, float]:
    """Side to buy and the full-Kelly fraction of bankroll, given belief p and YES price q."""
    if not (0 < p < 1 and 0 < q < 1):
        raise ValueError("p and q must be strictly between 0 and 1")
    if p > q:
        return Side.YES, (p - q) / (1 - q)
    if p < q:
        return Side.NO, (q - p) / q
    return None, 0.0


def size_trade(
    p: float,
    market: Market,
    bankroll: float,
    kelly_fraction: float,
    min_stake: float = 0.0,
) -> TradeDecision | None:
    """Return the trade an agent with belief p makes, or None if it should not trade."""
    if bankroll <= 0:
        return None
    q = lmsr.market_price(market)
    side, f_star = full_kelly(p, q)
    if side is None or f_star <= 0:
        return None

    stake = min(kelly_fraction * f_star * bankroll, bankroll)
    shares = lmsr.shares_for_cost(market.q_yes, market.q_no, market.b, side, stake)
    belief_cap = lmsr.shares_to_reach_price(market.q_yes, market.q_no, market.b, side, p)
    capped = belief_cap < shares
    shares = min(shares, belief_cap)
    if shares <= 0:
        return None

    cost = lmsr.cost_to_buy(market.q_yes, market.q_no, market.b, side, shares)
    if cost <= 0 or cost < min_stake:
        return None
    return TradeDecision(
        side=side,
        shares=shares,
        cost=cost,
        full_kelly=f_star,
        stake=stake,
        capped_at_belief=capped,
    )

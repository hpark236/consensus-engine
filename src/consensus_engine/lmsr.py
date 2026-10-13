"""Logarithmic market scoring rule (LMSR) market maker for a binary market.

Pure functions, no I/O and no LLM dependency. State is the outstanding share vector
(q_yes, q_no) and the liquidity parameter b.

    C(q)        = b * ln(exp(q_yes / b) + exp(q_no / b))
    price_yes   = exp(q_yes / b) / (exp(q_yes / b) + exp(q_no / b))
    trade cost  = C(q_after) - C(q_before)
    max loss    = b * ln(2)   (market maker's worst case, starting from q = (0, 0))

All computations are written in log-sum-exp / sigmoid form so they stay finite for large q / b.
"""

from __future__ import annotations

import math

from consensus_engine.models import Market, Side


def _logaddexp(a: float, b: float) -> float:
    hi = max(a, b)
    return hi + math.log1p(math.exp(-abs(a - b)))


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _logit(p: float) -> float:
    if not 0.0 < p < 1.0:
        raise ValueError(f"price must be strictly between 0 and 1, got {p}")
    return math.log(p) - math.log1p(-p)


def cost(q_yes: float, q_no: float, b: float) -> float:
    """LMSR cost function C(q)."""
    return b * _logaddexp(q_yes / b, q_no / b)


def price_yes(q_yes: float, q_no: float, b: float) -> float:
    return _sigmoid((q_yes - q_no) / b)


def price_no(q_yes: float, q_no: float, b: float) -> float:
    return _sigmoid((q_no - q_yes) / b)


def price(q_yes: float, q_no: float, b: float, side: Side) -> float:
    return price_yes(q_yes, q_no, b) if side is Side.YES else price_no(q_yes, q_no, b)


def _after(q_yes: float, q_no: float, side: Side, shares: float) -> tuple[float, float]:
    return (q_yes + shares, q_no) if side is Side.YES else (q_yes, q_no + shares)


def cost_to_buy(q_yes: float, q_no: float, b: float, side: Side, shares: float) -> float:
    """Credits charged for buying `shares` of `side` (negative shares = selling, negative cost)."""
    new_yes, new_no = _after(q_yes, q_no, side, shares)
    # Equivalent to cost(after) - cost(before), written in a cancellation-free form:
    # C(after) - C(before) = b * ln(1 - p + p * exp(shares / b)), p = current price of `side`.
    p = price(q_yes, q_no, b, side)
    x = shares / b
    if x >= 0:
        return b * math.log1p(p * math.expm1(x))
    # selling: same identity, kept finite when exp(x) underflows
    return cost(new_yes, new_no, b) - cost(q_yes, q_no, b)


def shares_for_cost(q_yes: float, q_no: float, b: float, side: Side, budget: float) -> float:
    """Number of `side` shares that cost exactly `budget` credits (inverse of cost_to_buy)."""
    if budget < 0:
        raise ValueError("budget must be non-negative")
    if budget == 0:
        return 0.0
    p = price(q_yes, q_no, b, side)
    # budget = b * ln(1 + p * (exp(x/b) - 1))  =>  x = b * ln(1 + expm1(budget/b) / p)
    u = budget / b
    if u < 1.0:
        return b * math.log1p(math.expm1(u) / p)
    # same expression rearranged so exp(u) is never formed: ln(e^u - 1 + p) - ln p
    return b * (u + math.log1p(-(1.0 - p) * math.exp(-u)) - math.log(p))


def shares_to_reach_price(
    q_yes: float, q_no: float, b: float, side: Side, target_yes: float
) -> float:
    """Shares of `side` that move the YES price to `target_yes`.

    Positive when buying `side` moves the price toward the target, negative otherwise.
    """
    shift = b * _logit(target_yes)  # required q_yes - q_no
    if side is Side.YES:
        return (q_no + shift) - q_yes
    return (q_yes - shift) - q_no


def max_loss(b: float) -> float:
    """Worst-case market maker loss for a binary LMSR market started at q = (0, 0)."""
    return b * math.log(2)


def market_maker_loss(q_yes: float, q_no: float, b: float, outcome_yes: bool) -> float:
    """Market maker loss at resolution for a market that started at q = (0, 0)."""
    payout = q_yes if outcome_yes else q_no
    collected = cost(q_yes, q_no, b) - cost(0.0, 0.0, b)
    return payout - collected


def market_price(market: Market) -> float:
    return price_yes(market.q_yes, market.q_no, market.b)


def apply_trade(market: Market, side: Side, shares: float) -> tuple[Market, float]:
    """Return the new market state and the credits charged for the trade."""
    charged = cost_to_buy(market.q_yes, market.q_no, market.b, side, shares)
    new_yes, new_no = _after(market.q_yes, market.q_no, side, shares)
    return market.model_copy(update={"q_yes": new_yes, "q_no": new_no}), charged

import random

import pytest

from consensus_engine import lmsr
from consensus_engine.kelly import full_kelly, size_trade
from consensus_engine.models import Market, Side


def market_at(price: float, b: float = 100.0) -> Market:
    m = Market(question_id="q", b=b)
    x = lmsr.shares_to_reach_price(0, 0, b, Side.YES, price)
    return m.model_copy(update={"q_yes": x})


def test_full_kelly_formulas():
    assert full_kelly(0.6, 0.5) == (Side.YES, pytest.approx(0.2))
    assert full_kelly(0.3, 0.5) == (Side.NO, pytest.approx(0.4))
    assert full_kelly(0.9, 0.6) == (Side.YES, pytest.approx(0.75))
    assert full_kelly(0.5, 0.5) == (None, 0.0)
    with pytest.raises(ValueError):
        full_kelly(1.0, 0.5)


def test_no_edge_no_trade():
    assert size_trade(0.5, market_at(0.5), 1000, 0.25) is None


def test_zero_bankroll_no_trade():
    assert size_trade(0.9, market_at(0.5), 0.0, 0.25) is None


def test_buys_yes_when_belief_above_price():
    d = size_trade(0.7, market_at(0.5, b=1000), 1000, 0.25)
    assert d.side is Side.YES
    assert d.cost == pytest.approx(0.25 * 0.4 * 1000)  # deep market: stake binds, not the cap
    assert not d.capped_at_belief


def test_buys_no_when_belief_below_price():
    d = size_trade(0.2, market_at(0.6), 1000, 0.25)
    assert d.side is Side.NO
    assert d.full_kelly == pytest.approx((0.6 - 0.2) / 0.6)


def test_never_overshoots_belief_and_never_exceeds_stake_or_bankroll():
    rng = random.Random(3)
    for _ in range(500):
        b = rng.choice([5.0, 50.0, 500.0])
        q = rng.uniform(0.02, 0.98)
        p = rng.uniform(0.01, 0.99)
        bankroll = rng.uniform(0, 5000)
        frac = rng.choice([0.1, 0.25, 0.5, 1.0])
        m = market_at(q, b)
        d = size_trade(p, m, bankroll, frac)
        if d is None:
            continue
        assert d.cost <= d.stake * (1 + 1e-9) + 1e-9
        assert d.cost <= bankroll * (1 + 1e-9)
        new_m, charged = lmsr.apply_trade(m, d.side, d.shares)
        assert charged == pytest.approx(d.cost)
        new_q = lmsr.market_price(new_m)
        if d.side is Side.YES:
            assert new_q <= p + 1e-9
        else:
            assert new_q >= p - 1e-9


def test_large_bankroll_capped_at_belief():
    d = size_trade(0.65, market_at(0.5, b=10), 1_000_000, 0.25)
    assert d.capped_at_belief
    m, _ = lmsr.apply_trade(market_at(0.5, b=10), d.side, d.shares)
    assert lmsr.market_price(m) == pytest.approx(0.65)


def test_fraction_scales_size_and_min_stake_filters():
    m = market_at(0.5)
    small = size_trade(0.6, m, 1000, 0.1)
    big = size_trade(0.6, m, 1000, 0.5)
    assert small.cost < big.cost
    assert size_trade(0.501, m, 1000, 0.25, min_stake=1.0) is None

import itertools
import math
import random

import pytest

from consensus_engine import lmsr
from consensus_engine.models import Market, Side

B_VALUES = [1.0, 10.0, 100.0, 2500.0]


def random_states(n=200, seed=1):
    rng = random.Random(seed)
    for _ in range(n):
        b = rng.choice(B_VALUES)
        yield rng.uniform(-20, 20) * b, rng.uniform(-20, 20) * b, b


def test_initial_price_is_half():
    for b in B_VALUES:
        assert lmsr.price_yes(0, 0, b) == pytest.approx(0.5)
        assert lmsr.cost(0, 0, b) == pytest.approx(b * math.log(2))


def test_prices_sum_to_one():
    for q_yes, q_no, b in random_states():
        total = lmsr.price_yes(q_yes, q_no, b) + lmsr.price_no(q_yes, q_no, b)
        assert total == pytest.approx(1.0, abs=1e-12)


def test_price_matches_cost_gradient():
    for q_yes, q_no, b in random_states(50):
        h = 1e-6 * b
        grad = (lmsr.cost(q_yes + h, q_no, b) - lmsr.cost(q_yes - h, q_no, b)) / (2 * h)
        assert grad == pytest.approx(lmsr.price_yes(q_yes, q_no, b), abs=1e-6)


def test_cost_to_buy_matches_cost_difference():
    for q_yes, q_no, b in random_states(100):
        for side, shares in [(Side.YES, 3.7), (Side.NO, 12.0), (Side.YES, -2.5), (Side.NO, -0.4)]:
            shares *= b / 10
            new_yes = q_yes + shares if side is Side.YES else q_yes
            new_no = q_no + shares if side is Side.NO else q_no
            expected = lmsr.cost(new_yes, new_no, b) - lmsr.cost(q_yes, q_no, b)
            got = lmsr.cost_to_buy(q_yes, q_no, b, side, shares)
            assert got == pytest.approx(expected, rel=1e-9, abs=1e-9 * b)


def test_cost_is_path_independent():
    rng = random.Random(7)
    for _ in range(50):
        b = rng.choice(B_VALUES)
        trades = [(rng.choice([Side.YES, Side.NO]), rng.uniform(-1, 3) * b) for _ in range(6)]
        totals = []
        for order in itertools.islice(itertools.permutations(trades), 0, 720, 97):
            m = Market(question_id="q", b=b)
            total = 0.0
            for side, shares in order:
                m, c = lmsr.apply_trade(m, side, shares)
                total += c
            totals.append(total)
            # equals the one-shot cost difference to the final state
            assert total == pytest.approx(lmsr.cost(m.q_yes, m.q_no, b) - lmsr.cost(0, 0, b))
        assert max(totals) - min(totals) == pytest.approx(0.0, abs=1e-8 * b)


def test_market_maker_loss_bounded_by_b_ln2():
    rng = random.Random(11)
    for _ in range(500):
        b = rng.choice(B_VALUES)
        m = Market(question_id="q", b=b)
        for _ in range(rng.randint(1, 20)):
            m, _ = lmsr.apply_trade(m, rng.choice([Side.YES, Side.NO]), rng.uniform(0, 5) * b)
        for outcome in (True, False):
            loss = lmsr.market_maker_loss(m.q_yes, m.q_no, b, outcome)
            assert loss <= lmsr.max_loss(b) + 1e-9 * b


def test_market_maker_loss_approaches_bound():
    b = 100.0
    # everyone piles into YES and YES wins: loss tends to b ln 2
    loss = lmsr.market_maker_loss(60 * b, 0.0, b, outcome_yes=True)
    assert loss == pytest.approx(lmsr.max_loss(b), rel=1e-9)
    assert lmsr.max_loss(b) == pytest.approx(b * math.log(2))


def test_shares_for_cost_inverts_cost_to_buy():
    for q_yes, q_no, b in random_states(100):
        for side in Side:
            for budget in [0.01 * b, 0.5 * b, 3 * b]:
                shares = lmsr.shares_for_cost(q_yes, q_no, b, side, budget)
                assert shares > 0
                assert lmsr.cost_to_buy(q_yes, q_no, b, side, shares) == pytest.approx(budget)
    assert lmsr.shares_for_cost(0, 0, 10, Side.YES, 0) == 0.0
    # budget thousands of times b must not overflow
    huge = lmsr.shares_for_cost(0, 0, 1.0, Side.YES, 5000.0)
    assert math.isfinite(huge) and huge > 5000.0
    with pytest.raises(ValueError):
        lmsr.shares_for_cost(0, 0, 10, Side.YES, -1)


def test_shares_to_reach_price():
    for q_yes, q_no, b in random_states(100):
        for side in Side:
            for target in [0.03, 0.4, 0.5, 0.77, 0.98]:
                x = lmsr.shares_to_reach_price(q_yes, q_no, b, side, target)
                new_yes = q_yes + x if side is Side.YES else q_yes
                new_no = q_no + x if side is Side.NO else q_no
                assert lmsr.price_yes(new_yes, new_no, b) == pytest.approx(target, abs=1e-9)
    with pytest.raises(ValueError):
        lmsr.shares_to_reach_price(0, 0, 10, Side.YES, 1.0)


def test_buying_moves_price_and_average_cost_between_prices():
    b = 50.0
    m = Market(question_id="q", b=b)
    before = lmsr.market_price(m)
    m2, c = lmsr.apply_trade(m, Side.YES, 20)
    after = lmsr.market_price(m2)
    assert after > before
    assert before < c / 20 < after
    m3, _ = lmsr.apply_trade(m2, Side.NO, 20)
    assert lmsr.market_price(m3) == pytest.approx(0.5)


def test_numerically_stable_for_extreme_states():
    b = 1.0
    assert lmsr.price_yes(1e5, 0, b) == 1.0
    assert lmsr.price_no(1e5, 0, b) == 0.0
    assert math.isfinite(lmsr.cost(1e5, -1e5, b))
    assert math.isfinite(lmsr.cost_to_buy(1e5, 0, b, Side.NO, 10.0))

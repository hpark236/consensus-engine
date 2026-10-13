import math
import random

import pytest

from consensus_engine import scoring


def test_brier_values():
    assert scoring.brier(1.0, True) == 0.0
    assert scoring.brier(0.5, True) == 0.25
    assert scoring.brier(0.5, False) == 0.25
    assert scoring.brier(0.8, False) == pytest.approx(0.64)


def test_log_loss_values_and_clipping():
    assert scoring.log_loss(0.5, True) == pytest.approx(math.log(2))
    assert scoring.log_loss(0.9, True) == pytest.approx(-math.log(0.9))
    assert scoring.log_loss(0.9, False) == pytest.approx(-math.log(0.1))
    assert math.isfinite(scoring.log_loss(0.0, True))
    assert scoring.log_loss(0.0, True) == pytest.approx(-math.log(scoring.LOG_EPS))


def test_scores_are_proper():
    # expected score is minimised by reporting the true probability
    true_p = 0.7
    grid = [i / 100 for i in range(1, 100)]

    def expected(fn, r):
        return true_p * fn(r, True) + (1 - true_p) * fn(r, False)

    for fn in (scoring.brier, scoring.log_loss):
        best = min(grid, key=lambda r: expected(fn, r))
        assert best == pytest.approx(true_p)


def test_means_and_empty():
    preds = [(0.9, True), (0.2, False)]
    assert scoring.mean_brier(preds) == pytest.approx((0.01 + 0.04) / 2)
    with pytest.raises(ValueError):
        scoring.mean_log_loss([])


def test_calibration_buckets_shape_and_edges():
    buckets = scoring.calibration_buckets([(0.0, False), (0.05, False), (0.95, True), (1.0, True)])
    assert len(buckets) == 10
    assert buckets[0].count == 2 and buckets[0].observed_freq == 0.0
    assert buckets[9].count == 2 and buckets[9].observed_freq == 1.0
    assert buckets[5].count == 0 and buckets[5].mean_p is None


def test_calibrated_forecaster_has_low_ece():
    rng = random.Random(0)
    preds = []
    for _ in range(20000):
        p = rng.random()
        preds.append((p, rng.random() < p))
    ece = scoring.expected_calibration_error(scoring.calibration_buckets(preds))
    assert ece < 0.02
    overconfident = [(0.99 if o else 0.01, rng.random() < 0.5) for _, o in preds]
    assert scoring.expected_calibration_error(scoring.calibration_buckets(overconfident)) > 0.4


def test_reputation_weight():
    assert scoring.reputation_weight([]) == 1.0
    good = scoring.reputation_weight([scoring.log_loss(0.9, True)] * 10)
    bad = scoring.reputation_weight([scoring.log_loss(0.9, False)] * 10)
    coin = scoring.reputation_weight([math.log(2)] * 10)
    assert good > 1.0 > bad > 0
    assert coin == pytest.approx(1.0)
    # more evidence of the same skill moves the weight further from 1
    assert scoring.reputation_weight([scoring.log_loss(0.9, True)] * 50) > good


def test_weighted_mean():
    assert scoring.weighted_mean([0.2, 0.8], [1, 3]) == pytest.approx(0.65)
    with pytest.raises(ValueError):
        scoring.weighted_mean([0.5], [0])
    with pytest.raises(ValueError):
        scoring.weighted_mean([], [])

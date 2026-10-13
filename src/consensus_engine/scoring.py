"""Proper scoring rules, calibration and reputation weights. Pure functions."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

LOG_EPS = 1e-6
COIN_FLIP_LOG_LOSS = math.log(2)

Prediction = tuple[float, bool]  # (probability of YES, outcome was YES)


def brier(p: float, outcome: bool) -> float:
    """Squared error of the YES probability. 0 is perfect, 0.25 is a coin flip."""
    return (p - (1.0 if outcome else 0.0)) ** 2


def log_loss(p: float, outcome: bool, eps: float = LOG_EPS) -> float:
    """Negative log likelihood of the realised outcome. ln(2) is a coin flip."""
    p = min(max(p, eps), 1.0 - eps)
    return -math.log(p if outcome else 1.0 - p)


def mean_brier(preds: Iterable[Prediction]) -> float:
    scores = [brier(p, o) for p, o in preds]
    if not scores:
        raise ValueError("no predictions")
    return sum(scores) / len(scores)


def mean_log_loss(preds: Iterable[Prediction]) -> float:
    scores = [log_loss(p, o) for p, o in preds]
    if not scores:
        raise ValueError("no predictions")
    return sum(scores) / len(scores)


@dataclass(frozen=True)
class CalibrationBucket:
    lower: float
    upper: float
    count: int
    mean_p: float | None  # average forecast in the bucket
    observed_freq: float | None  # fraction of YES outcomes in the bucket


def calibration_buckets(
    preds: Iterable[Prediction], n_buckets: int = 10
) -> list[CalibrationBucket]:
    """Reliability diagram data: equal-width probability buckets, [lo, hi) except the last."""
    if n_buckets < 1:
        raise ValueError("n_buckets must be >= 1")
    sums = [[0, 0.0, 0] for _ in range(n_buckets)]  # count, sum_p, yes_count
    for p, o in preds:
        i = min(int(p * n_buckets), n_buckets - 1)
        sums[i][0] += 1
        sums[i][1] += p
        sums[i][2] += int(o)
    out = []
    for i, (count, sum_p, yes) in enumerate(sums):
        out.append(
            CalibrationBucket(
                lower=i / n_buckets,
                upper=(i + 1) / n_buckets,
                count=count,
                mean_p=sum_p / count if count else None,
                observed_freq=yes / count if count else None,
            )
        )
    return out


def expected_calibration_error(buckets: Sequence[CalibrationBucket]) -> float:
    """Count-weighted mean |forecast - observed frequency| across non-empty buckets."""
    total = sum(b.count for b in buckets)
    if total == 0:
        raise ValueError("no predictions")
    return sum(b.count * abs(b.mean_p - b.observed_freq) for b in buckets if b.count) / total


def reputation_weight(
    log_losses: Sequence[float],
    prior_strength: float = 5.0,
    temperature: float = 3.0,
    floor: float = 1e-6,
) -> float:
    """Reputation multiplier from an agent's history of log losses.

    skill = ln(2) - mean log loss (positive means better than a coin flip). It is shrunk
    toward 0 by n / (n + prior_strength) so a short lucky streak does not dominate, then
    mapped to weight = exp(temperature * shrunk_skill). No history gives weight 1.
    """
    if not log_losses:
        return 1.0
    n = len(log_losses)
    skill = COIN_FLIP_LOG_LOSS - sum(log_losses) / n
    shrunk = skill * n / (n + prior_strength)
    return max(math.exp(temperature * shrunk), floor)


def weighted_mean(values: Sequence[float], weights: Sequence[float]) -> float:
    if len(values) != len(weights) or not values:
        raise ValueError("values and weights must be non-empty and the same length")
    total = sum(weights)
    if total <= 0:
        raise ValueError("weights must sum to a positive number")
    return sum(v * w for v, w in zip(values, weights, strict=True)) / total

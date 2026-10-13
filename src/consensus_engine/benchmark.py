"""Public prediction-market benchmark interface (stub for phase 1).

Read-only data use only: no trading, no account, no authentication. The importer that
fills this in is a later phase; for now this fixes the shape the comparison report needs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class BenchmarkPrice:
    source: str  # e.g. "polymarket"
    market_id: str
    p_yes: float  # public price, normalised to a probability in [0, 1]
    observed_at: datetime


class BenchmarkSource(Protocol):
    name: str

    async def price_at(self, market_id: str, at: datetime) -> BenchmarkPrice | None:
        """Public YES price closest to `at`, or None if unavailable."""
        ...


class PolymarketBenchmark:
    name = "polymarket"

    async def price_at(self, market_id: str, at: datetime) -> BenchmarkPrice | None:
        raise NotImplementedError("Polymarket benchmark importer is not built yet")

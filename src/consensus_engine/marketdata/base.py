"""MarketDataSource interface and shared helpers. Read-only: nothing here can place an order."""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from collections import Counter
from datetime import UTC, datetime

from consensus_engine.marketdata.models import ExternalMarket, ExternalQuote, Source

log = logging.getLogger("consensus_engine.marketdata")

# Markets skipped for not being plain binary, by (source, reason). Every skip is also logged.
SKIPPED: Counter[tuple[str, str]] = Counter()


def record_skip(source: str, market_id: object, reason: str) -> None:
    SKIPPED[(source, reason)] += 1
    log.info("%s: skipping %s (%s)", source, market_id, reason)


_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "will", "and", "for", "with", "what", "than", "from", "this", "that", "above"}


def query_tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) >= 3 and w not in _STOP}


def match_score(query: str, *texts: str) -> int:
    haystack = query_tokens(" ".join(texts))
    return len(query_tokens(query) & haystack)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def to_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


class MarketDataSource(ABC):
    name: Source

    @abstractmethod
    async def search(self, query: str, limit: int = 10) -> list[ExternalMarket]:
        """Open binary markets matching a free-text query, best match first."""

    @abstractmethod
    async def get_market(self, market_id: str) -> ExternalMarket: ...

    @abstractmethod
    async def get_quote(self, market_id: str) -> ExternalQuote: ...

    @abstractmethod
    async def price_history(
        self, market_id: str, start: datetime, end: datetime
    ) -> list[ExternalQuote]: ...

    @abstractmethod
    async def list_open_binary(self, max_pages: int = 3) -> list[ExternalMarket]:
        """Open binary markets; multi-outcome (>2 outcome) markets are skipped and logged."""

    @abstractmethod
    async def aclose(self) -> None: ...

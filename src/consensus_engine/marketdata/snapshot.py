"""Fetch and store a quote for every linked external market of a question."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from consensus_engine.llm.prompts import ExternalPrice
from consensus_engine.marketdata.base import MarketDataSource
from consensus_engine.marketdata.http import MarketDataError
from consensus_engine.marketdata.models import ExternalQuote
from consensus_engine.store import Store


@dataclass
class SnapshotResult:
    question_id: str
    quotes: list[ExternalQuote] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


async def snapshot_question(
    store: Store,
    sources: dict[str, MarketDataSource],
    question_id: str,
    *,
    run_id: str | None = None,
    phase: str = "snapshot",
) -> SnapshotResult:
    """Quote every linked market now and store the quotes. Failures are reported, not raised."""
    result = SnapshotResult(question_id)
    refs = store.external_refs(question_id)

    async def one(source: str, market_id: str) -> ExternalQuote | str:
        src = sources.get(source)
        if src is None:
            return f"{source}:{market_id}: no source configured"
        try:
            if store.get_external_market(source, market_id) is None:  # e.g. links from YAML
                store.save_external_market(await src.get_market(market_id))
            return await src.get_quote(market_id)
        except (MarketDataError, ValueError, KeyError) as e:
            return f"{source}:{market_id}: {type(e).__name__}: {e}"

    for item in await asyncio.gather(*(one(r.source, r.market_id) for r in refs)):
        if isinstance(item, str):
            result.errors.append(item)
        else:
            result.quotes.append(item)
    if result.quotes:
        store.save_quotes(result.quotes, question_id=question_id, run_id=run_id, phase=phase)
    return result


def depth_text(q: ExternalQuote) -> str:
    if q.liquidity_usd is not None:
        return f"liquidity ${q.liquidity_usd:,.0f}"
    if q.open_interest is not None:
        return f"open interest {q.open_interest:,.0f} contracts"
    return "liquidity unknown"


def as_external_prices(quotes: list[ExternalQuote]) -> list[ExternalPrice]:
    return [
        ExternalPrice(q.source, q.probability, depth_text(q))
        for q in quotes
        if q.probability is not None
    ]

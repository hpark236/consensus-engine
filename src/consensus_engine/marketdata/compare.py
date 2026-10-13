"""Per-question comparison: engine vs blind average vs Polymarket vs Kalshi, with depth flags.

Divergence from a thin external market is a possible edge; divergence from a deep market more
likely means the engine is wrong. Each run mode (independent, market_informed) is reported
separately.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from consensus_engine.config import MarketDataSettings
from consensus_engine.marketdata.models import ExternalQuote
from consensus_engine.store import RunRow, Store, as_utc

Depth = Literal["deep", "thin", "unknown"]


def depth_class(q: ExternalQuote, s: MarketDataSettings) -> Depth:
    if q.liquidity_usd is not None:
        return "deep" if q.liquidity_usd >= s.deep_liquidity_usd else "thin"
    if q.open_interest is not None:
        return "deep" if q.open_interest >= s.deep_open_interest else "thin"
    return "unknown"


def divergence_flag(divergence: float, depth: Depth, s: MarketDataSettings) -> str | None:
    if abs(divergence) < s.divergence_flag:
        return None
    return {
        "thin": "possible edge: engine diverges from a thin market",
        "deep": "engine likely wrong: diverges from a deep market",
        "unknown": "engine diverges; market depth unknown",
    }[depth]


@dataclass
class ExternalView:
    source: str
    market_id: str
    title: str
    probability: float | None
    quote_at: datetime | None
    stale: bool
    liquidity_usd: float | None
    open_interest: float | None
    depth: Depth
    divergence: float | None  # engine price minus external price
    flag: str | None


@dataclass
class Comparison:
    question_id: str
    mode: str
    run_id: str
    run_at: datetime
    engine_price: float
    reputation_weighted: float | None
    blind_average: float | None
    externals: list[ExternalView] = field(default_factory=list)

    def venue(self, source: str) -> ExternalView | None:
        return next((e for e in self.externals if e.source == source), None)

    @property
    def venue_divergence(self) -> float | None:
        pm, ks = self.venue("polymarket"), self.venue("kalshi")
        if pm and ks and pm.probability is not None and ks.probability is not None:
            return pm.probability - ks.probability
        return None


def build_comparisons(store: Store, question_id: str, s: MarketDataSettings) -> list[Comparison]:
    """Latest run per mode, compared against the quote closest to that run."""
    latest: dict[str, RunRow] = {}
    for run in store.runs_for_question(question_id):
        latest[run.mode] = run
    refs = store.external_refs(question_id)
    out = []
    for mode, run in sorted(latest.items()):
        cmp = Comparison(
            question_id=question_id,
            mode=mode,
            run_id=run.id,
            run_at=as_utc(run.finished_at),
            engine_price=run.final_price,
            reputation_weighted=run.reputation_weighted_average,
            blind_average=run.blind_average,
        )
        for ref in refs:
            quote = store.closest_quote(
                ref.source, ref.market_id, run.finished_at, store.max_staleness
            )
            stale = quote is None
            if quote is None:  # fall back to the latest quote, marked stale
                history = store.quotes(ref.source, ref.market_id)
                quote = history[-1] if history else None
            market = store.get_external_market(ref.source, ref.market_id)
            title = market.title if market else ""
            if quote is None or quote.probability is None:
                cmp.externals.append(
                    ExternalView(
                        ref.source,
                        ref.market_id,
                        title,
                        None,
                        None,
                        True,
                        None,
                        None,
                        "unknown",
                        None,
                        None,
                    )
                )
                continue
            depth = depth_class(quote, s)
            div = run.final_price - quote.probability
            cmp.externals.append(
                ExternalView(
                    source=ref.source,
                    market_id=ref.market_id,
                    title=title,
                    probability=quote.probability,
                    quote_at=quote.timestamp,
                    stale=stale,
                    liquidity_usd=quote.liquidity_usd,
                    open_interest=quote.open_interest,
                    depth=depth,
                    divergence=div,
                    flag=divergence_flag(div, depth, s),
                )
            )
        out.append(cmp)
    return out


def _p(x: float | None) -> str:
    return "  n/a" if x is None else f"{x:.3f}"


def format_comparison(c: Comparison) -> str:
    lines = [
        f"{c.question_id}  [{c.mode}]  run {c.run_id[:12]} at {c.run_at:%Y-%m-%d %H:%M} UTC",
        f"  Engine market price          {_p(c.engine_price)}",
        f"  Reputation-weighted belief   {_p(c.reputation_weighted)}",
        f"  Blind round-0 average        {_p(c.blind_average)}",
    ]
    if not c.externals:
        lines.append("  No linked external markets (use link-search).")
    for e in c.externals:
        if e.depth == "unknown" and e.liquidity_usd is None and e.open_interest is None:
            depth = "depth unknown"
        elif e.liquidity_usd is not None:
            depth = f"{e.depth}, liquidity ${e.liquidity_usd:,.0f}"
        else:
            depth = f"{e.depth}, open interest {e.open_interest:,.0f}"
        stale = "  [STALE quote]" if e.stale and e.probability is not None else ""
        div = "" if e.divergence is None else f"  divergence {e.divergence:+.3f}"
        lines.append(
            f"  {e.source.capitalize():<11} {e.market_id[:30]:<30} {_p(e.probability)}"
            f"  ({depth}){div}{stale}"
        )
        if e.flag:
            lines.append(f"      FLAG: {e.flag}")
    if c.venue_divergence is not None:
        lines.append(f"  Polymarket minus Kalshi       {c.venue_divergence:+.3f}")
    return "\n".join(lines)

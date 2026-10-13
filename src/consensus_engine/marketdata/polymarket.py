"""Polymarket public market data: Gamma for discovery/metadata, CLOB for prices (read-only).

Gamma returns `outcomes`, `outcomePrices` and `clobTokenIds` as JSON strings inside the JSON
document; they are decoded explicitly. Two-outcome markets are binary (YES is the "Yes" outcome,
or the first outcome when the labels are e.g. team names). Markets with more than two outcomes
are skipped and logged.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime

from consensus_engine.marketdata.base import (
    MarketDataSource,
    log,
    match_score,
    parse_time,
    to_float,
)
from consensus_engine.marketdata.http import HTTPCache, ReadOnlyHTTP
from consensus_engine.marketdata.models import ExternalMarket, ExternalQuote, top_of_book
from consensus_engine.models import utcnow

GAMMA_URL = "https://gamma-api.polymarket.com"
CLOB_URL = "https://clob.polymarket.com"
META_TTL_S = 300
QUOTE_TTL_S = 10


def json_list(value: object) -> list:
    """Decode a Gamma JSON-string list ('["Yes", "No"]'); pass real lists through."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        decoded = json.loads(value)
        if isinstance(decoded, list):
            return decoded
    raise ValueError(f"expected a JSON list, got {value!r}")


def parse_market(m: dict, event: dict | None = None) -> ExternalMarket | None:
    outcomes = json_list(m.get("outcomes"))
    if len(outcomes) != 2:
        log.info("polymarket: skipping %s (%d outcomes, binary only)", m.get("id"), len(outcomes))
        return None
    yes_idx = outcomes.index("Yes") if "Yes" in outcomes else 0
    tokens = json_list(m.get("clobTokenIds"))
    prices = [to_float(p) for p in json_list(m.get("outcomePrices"))]
    if not m.get("closed"):
        status, outcome = "open", None
    elif (
        m.get("umaResolutionStatus") == "resolved"
        and len(prices) == 2
        and None not in prices
        and max(prices) >= 0.99
    ):
        status, outcome = "resolved", prices[yes_idx] >= 0.99
    else:
        status, outcome = "closed", None

    events = [event] if event else (m.get("events") or [])
    ev = events[0] if events else {}
    title = m.get("question") or ev.get("title") or str(m.get("id"))
    if outcomes[yes_idx] != "Yes":
        title = f"{title} (YES = {outcomes[yes_idx]})"
    criteria = (m.get("description") or "").strip()
    if m.get("resolutionSource"):
        criteria += f"\nResolution source: {m['resolutionSource']}"
    slug = ev.get("slug")
    return ExternalMarket(
        source="polymarket",
        id=str(m["id"]),
        title=title,
        resolution_criteria=criteria or "(no description published)",
        close_date=parse_time(m.get("endDate")),
        status=status,
        outcome=outcome,
        multi_outcome=bool(m.get("negRisk"))
        or bool(m.get("groupItemTitle"))
        or len(ev.get("markets") or []) > 1,
        event_title=ev.get("title", ""),
        yes_label=outcomes[yes_idx],
        url=f"https://polymarket.com/event/{slug}" if slug else None,
        meta={
            "yes_token_id": str(tokens[yes_idx]) if len(tokens) == 2 else "",
            "condition_id": m.get("conditionId", ""),
            "slug": m.get("slug", ""),
        },
    )


class PolymarketSource(MarketDataSource):
    name = "polymarket"

    def __init__(
        self,
        gamma: ReadOnlyHTTP | None = None,
        clob: ReadOnlyHTTP | None = None,
        *,
        cache: HTTPCache | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.gamma = gamma or ReadOnlyHTTP(GAMMA_URL, rps=4, cache=cache)
        self.clob = clob or ReadOnlyHTTP(CLOB_URL, rps=8, cache=cache)
        self.clock = clock

    async def aclose(self) -> None:
        await self.gamma.aclose()
        await self.clob.aclose()

    async def _raw(self, market_id: str, ttl_s: float) -> dict:
        return await self.gamma.get_json(f"/markets/{market_id}", ttl_s=ttl_s)

    async def get_market(self, market_id: str) -> ExternalMarket:
        parsed = parse_market(await self._raw(market_id, META_TTL_S))
        if parsed is None:
            raise ValueError(f"polymarket market {market_id} is not binary")
        return parsed

    async def get_quote(self, market_id: str) -> ExternalQuote:
        raw = await self._raw(market_id, QUOTE_TTL_S)
        market = parse_market(raw)
        if market is None:
            raise ValueError(f"polymarket market {market_id} is not binary")
        token = market.meta["yes_token_id"]
        bid = ask = mid = None
        if token and market.status == "open":
            book = await self.clob.get_json("/book", {"token_id": token}, ttl_s=QUOTE_TTL_S)
            bids = [to_float(level["price"]) for level in book.get("bids") or []]
            asks = [to_float(level["price"]) for level in book.get("asks") or []]
            bid = max((p for p in bids if p is not None), default=None)
            ask = min((p for p in asks if p is not None), default=None)
            mid_body = await self.clob.get_json("/midpoint", {"token_id": token}, ttl_s=QUOTE_TTL_S)
            mid = to_float(mid_body.get("mid"))
        last = to_float(raw.get("lastTradePrice"))
        bid, ask, derived_mid, spread = top_of_book(bid, ask, last)
        return ExternalQuote(
            source="polymarket",
            market_id=market.id,
            timestamp=self.clock(),
            midpoint=mid if mid is not None else derived_mid,
            best_bid=bid,
            best_ask=ask,
            spread=spread,
            last_price=last,
            volume=to_float(raw.get("volumeNum")) or to_float(raw.get("volume")),
            liquidity_usd=to_float(raw.get("liquidityNum")) or to_float(raw.get("liquidity")),
        )

    async def price_history(
        self, market_id: str, start: datetime, end: datetime, fidelity_minutes: int = 60
    ) -> list[ExternalQuote]:
        market = await self.get_market(market_id)
        token = market.meta["yes_token_id"]
        if not token:
            return []
        body = await self.clob.get_json(
            "/prices-history",
            {
                "market": token,
                "startTs": int(start.timestamp()),
                "endTs": int(end.timestamp()),
                "fidelity": fidelity_minutes,
            },
        )
        return [
            ExternalQuote(
                source="polymarket",
                market_id=market.id,
                timestamp=datetime.fromtimestamp(point["t"], UTC),
                midpoint=float(point["p"]),
            )
            for point in body.get("history") or []
        ]

    async def search(self, query: str, limit: int = 10) -> list[ExternalMarket]:
        body = await self.gamma.get_json(
            "/public-search",
            {"q": query, "limit_per_type": 10, "events_status": "active"},
            ttl_s=META_TTL_S,
        )
        markets = []
        for event in body.get("events") or []:
            for m in event.get("markets") or []:
                parsed = parse_market(m, event)
                if parsed is not None and parsed.status == "open":
                    markets.append(parsed)
        markets.sort(key=lambda m: -match_score(query, m.title, m.event_title))
        return markets[:limit]

    async def list_open_binary(
        self, max_pages: int = 3, page_size: int = 100
    ) -> list[ExternalMarket]:
        out = []
        for page in range(max_pages):
            rows = await self.gamma.get_json(
                "/markets",
                {
                    "active": "true",
                    "closed": "false",
                    "order": "volume24hr",
                    "ascending": "false",
                    "limit": page_size,
                    "offset": page * page_size,
                },
                ttl_s=META_TTL_S,
            )
            out += [p for m in rows if (p := parse_market(m)) is not None]
            if len(rows) < page_size:
                break
        return out

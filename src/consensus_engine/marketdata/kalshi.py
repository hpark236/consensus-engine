"""Kalshi public market data (read-only, unauthenticated GETs).

Prices arrive either as dollar strings (`yes_bid_dollars: "0.7900"`) or, on older payloads, as
integer cents (`yes_bid: 79`). Both are normalised to probabilities in [0, 1].
Kalshi has no search endpoint, so search matches the series list, then loads open events.
Multivariate combo markets (parlays) and non-binary markets are skipped and logged.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from consensus_engine.marketdata.base import (
    MarketDataSource,
    match_score,
    parse_time,
    record_skip,
    to_float,
)
from consensus_engine.marketdata.http import HTTPCache, NotFound, ReadOnlyHTTP
from consensus_engine.marketdata.models import ExternalMarket, ExternalQuote, top_of_book
from consensus_engine.models import utcnow

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"
OPEN = {"active", "open", "initialized", "unopened"}
RESOLVED = {"finalized", "settled"}
SERIES_TTL_S = 6 * 3600
EVENT_TTL_S = 3600
QUOTE_TTL_S = 10


def price(m: dict, field: str) -> float | None:
    """Dollar-string field if present, else legacy integer cents."""
    dollars = to_float(m.get(f"{field}_dollars"))
    if dollars is not None:
        return dollars
    cents = to_float(m.get(field))
    return cents / 100 if cents is not None else None


def size(m: dict, field: str) -> float | None:
    value = to_float(m.get(f"{field}_fp"))
    return value if value is not None else to_float(m.get(field))


def skip_reason(m: dict) -> str | None:
    if m.get("mve_collection_ticker"):
        return "multivariate combo market"  # parlays, not a single binary question
    if m.get("market_type", "binary") != "binary":
        return f"non-binary market type {m.get('market_type')!r}"
    return None


def parse_market(m: dict, event: dict | None = None) -> ExternalMarket | None:
    reason = skip_reason(m)
    if reason:
        record_skip("kalshi", m.get("ticker"), reason)
        return None
    event = event or {}
    status_raw = m.get("status", "")
    result = m.get("result") or ""
    if status_raw in RESOLVED and result in ("yes", "no"):
        status, outcome = "resolved", result == "yes"
    elif status_raw in OPEN:
        status, outcome = "open", None
    else:
        status, outcome = "closed", None
    title = m.get("title") or event.get("title") or m["ticker"]
    sub = m.get("yes_sub_title") or ""
    if sub and sub.lower() not in title.lower():
        title = f"{title}: {sub}"
    rules = "\n".join(x for x in (m.get("rules_primary"), m.get("rules_secondary")) if x)
    n_markets = len(event.get("markets") or [])
    return ExternalMarket(
        source="kalshi",
        id=m["ticker"],
        title=title,
        resolution_criteria=rules or "(no rules text published)",
        close_date=parse_time(m.get("close_time")),
        status=status,
        outcome=outcome,
        multi_outcome=bool(event.get("mutually_exclusive")) or n_markets > 1,
        event_title=event.get("title", ""),
        meta={
            "event_ticker": m.get("event_ticker", ""),
            "series_ticker": event.get("series_ticker", ""),
        },
    )


def quote_from_market(m: dict, observed_at: datetime) -> ExternalQuote:
    bid, ask, mid, spread = top_of_book(
        price(m, "yes_bid"), price(m, "yes_ask"), price(m, "last_price")
    )
    return ExternalQuote(
        source="kalshi",
        market_id=m["ticker"],
        timestamp=observed_at,
        midpoint=mid,
        best_bid=bid,
        best_ask=ask,
        spread=spread,
        last_price=price(m, "last_price"),
        volume=size(m, "volume"),
        open_interest=size(m, "open_interest"),
    )


class KalshiSource(MarketDataSource):
    name = "kalshi"

    def __init__(
        self,
        http: ReadOnlyHTTP | None = None,
        *,
        cache: HTTPCache | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.http = http or ReadOnlyHTTP(BASE_URL, rps=8, cache=cache)
        self.clock = clock

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _event(self, event_ticker: str) -> dict:
        body = await self.http.get_json(f"/events/{event_ticker}", ttl_s=EVENT_TTL_S)
        event = dict(body.get("event") or {})
        event["markets"] = body.get("markets") or event.get("markets") or []
        return event

    async def _raw_market(self, ticker: str, ttl_s: float) -> dict:
        try:
            body = await self.http.get_json(f"/markets/{ticker}", ttl_s=ttl_s)
        except NotFound:  # settled markets move to the historical endpoint
            body = await self.http.get_json(f"/historical/markets/{ticker}", ttl_s=EVENT_TTL_S)
        return body["market"]

    async def get_market(self, market_id: str) -> ExternalMarket:
        m = await self._raw_market(market_id, ttl_s=QUOTE_TTL_S)
        event = await self._event(m["event_ticker"]) if m.get("event_ticker") else {}
        parsed = parse_market(m, event)
        if parsed is None:
            raise ValueError(f"kalshi market {market_id} is not a plain binary market")
        return parsed

    async def get_orderbook(self, market_id: str) -> tuple[float | None, float | None]:
        """Best YES bid and best YES ask (1 - best NO bid) from the order book."""
        body = await self.http.get_json(f"/markets/{market_id}/orderbook", {"depth": 5})
        book = body.get("orderbook_fp") or body.get("orderbook") or {}
        yes = [to_float(level[0]) for level in book.get("yes_dollars") or []]
        no = [to_float(level[0]) for level in book.get("no_dollars") or []]
        if not yes and book.get("yes"):  # legacy cents
            yes = [level[0] / 100 for level in book["yes"]]
            no = [level[0] / 100 for level in book.get("no") or []]
        best_bid = max((p for p in yes if p is not None), default=None)
        best_no = max((p for p in no if p is not None), default=None)
        return best_bid, (1 - best_no if best_no is not None else None)

    async def get_quote(self, market_id: str) -> ExternalQuote:
        m = await self._raw_market(market_id, ttl_s=QUOTE_TTL_S)
        quote = quote_from_market(m, self.clock())
        if quote.best_bid is None and quote.best_ask is None:
            bid, ask = await self.get_orderbook(market_id)
            bid, ask, mid, spread = top_of_book(bid, ask, quote.last_price)
            quote = quote.model_copy(
                update={"best_bid": bid, "best_ask": ask, "midpoint": mid, "spread": spread}
            )
        return quote

    async def price_history(
        self, market_id: str, start: datetime, end: datetime, period_minutes: int = 60
    ) -> list[ExternalQuote]:
        market = await self.get_market(market_id)
        series = market.meta.get("series_ticker")
        if not series:
            return []
        body = await self.http.get_json(
            f"/series/{series}/markets/{market_id}/candlesticks",
            {
                "start_ts": int(start.timestamp()),
                "end_ts": int(end.timestamp()),
                "period_interval": period_minutes,
            },
        )
        quotes = []
        for c in body.get("candlesticks") or []:
            bid = to_float((c.get("yes_bid") or {}).get("close_dollars"))
            ask = to_float((c.get("yes_ask") or {}).get("close_dollars"))
            close = to_float((c.get("price") or {}).get("close_dollars"))
            bid, ask, mid, spread = top_of_book(bid, ask, close)
            quotes.append(
                ExternalQuote(
                    source="kalshi",
                    market_id=market_id,
                    timestamp=datetime.fromtimestamp(c["end_period_ts"], UTC),
                    midpoint=mid,
                    best_bid=bid,
                    best_ask=ask,
                    spread=spread,
                    last_price=close,
                    volume=to_float(c.get("volume_fp")),
                    open_interest=to_float(c.get("open_interest_fp")),
                )
            )
        return quotes

    async def _events_markets(self, params: dict, max_pages: int) -> list[ExternalMarket]:
        out: list[ExternalMarket] = []
        cursor = None
        for _ in range(max_pages):
            body = await self.http.get_json(
                "/events",
                {**params, "with_nested_markets": "true", "cursor": cursor},
                ttl_s=EVENT_TTL_S,
            )
            for event in body.get("events") or []:
                for m in event.get("markets") or []:
                    parsed = parse_market(m, event)
                    if parsed is not None and parsed.status == "open":
                        out.append(parsed)
            cursor = body.get("cursor")
            if not cursor:
                break
        return out

    async def search(
        self, query: str, limit: int = 10, max_series: int = 5
    ) -> list[ExternalMarket]:
        body = await self.http.get_json("/series", ttl_s=SERIES_TTL_S)
        scored = []
        for s in body.get("series") or []:
            score = match_score(
                query, s.get("title", ""), s.get("ticker", ""), *(s.get("tags") or [])
            )
            if score:
                scored.append((score, s["ticker"]))
        scored.sort(key=lambda x: (-x[0], x[1]))
        markets: list[ExternalMarket] = []
        for _, series in scored[:max_series]:
            markets += await self._events_markets(
                {"series_ticker": series, "status": "open", "limit": 50}, max_pages=1
            )
        markets.sort(key=lambda m: -match_score(query, m.title, m.event_title))
        return markets[:limit]

    async def list_open_binary(self, max_pages: int = 3) -> list[ExternalMarket]:
        return await self._events_markets({"status": "open", "limit": 200}, max_pages)

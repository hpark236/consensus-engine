"""KalshiSource against recorded real responses. No network."""

import asyncio
import logging
from datetime import UTC, datetime

import pytest

from consensus_engine.marketdata.http import ReadOnlyHTTP
from consensus_engine.marketdata.kalshi import BASE_URL, KalshiSource, parse_market, price

from .marketdata_helpers import FixtureTransport, load, no_sleep

P = "/trade-api/v2"
MARKET = load("kalshi/market.json")["market"]
TICKER = MARKET["ticker"]
EVENT = MARKET["event_ticker"]
NOW = datetime(2026, 10, 14, 12, tzinfo=UTC)


def source(routes):
    transport = FixtureTransport(routes)
    http = ReadOnlyHTTP(BASE_URL, transport=transport, sleep=no_sleep)
    return KalshiSource(http, clock=lambda: NOW), transport


def run(coro):
    return asyncio.run(coro)


def test_price_handles_dollars_and_cents():
    assert price({"yes_bid_dollars": "0.7900"}, "yes_bid") == pytest.approx(0.79)
    assert price({"yes_bid": 79}, "yes_bid") == pytest.approx(0.79)
    assert price({}, "yes_bid") is None


def test_get_market_and_quote():
    src, _ = source(
        {f"{P}/markets/{TICKER}": "kalshi/market.json", f"{P}/events/{EVENT}": "kalshi/event.json"}
    )
    m = run(src.get_market(TICKER))
    assert m.source == "kalshi" and m.id == TICKER and m.status == "open"
    assert "Revenue Guidance" in m.title
    assert m.resolution_criteria.startswith("If ")
    assert m.multi_outcome  # 19 markets in the event
    assert m.meta["series_ticker"] == "KXEARNINGSMENTIONPLTR"

    q = run(src.get_quote(TICKER))
    assert q.best_bid == pytest.approx(0.79) and q.best_ask == pytest.approx(0.87)
    assert q.midpoint == pytest.approx(0.83) and q.spread == pytest.approx(0.08)
    assert q.open_interest == pytest.approx(5443.24)
    assert q.timestamp == NOW


def test_quote_falls_back_to_orderbook():
    bare = {"market": {**MARKET, "yes_bid_dollars": "0.0000", "yes_ask_dollars": "1.0000"}}
    src, _ = source(
        {f"{P}/markets/{TICKER}": bare, f"{P}/markets/{TICKER}/orderbook": "kalshi/orderbook.json"}
    )
    q = run(src.get_quote(TICKER))
    assert q.best_bid == pytest.approx(0.79)  # max YES bid
    assert q.best_ask == pytest.approx(0.87)  # 1 - max NO bid (0.13)


def test_settled_market_via_historical_endpoint():
    settled = load("kalshi/markets_settled.json")["markets"]
    yes_market = next(m for m in settled if m["result"] == "yes")
    t = yes_market["ticker"]
    src, transport = source(
        {
            f"{P}/historical/markets/{t}": {"market": yes_market},
            f"{P}/events/{yes_market['event_ticker']}": {"event": {}, "markets": []},
        }
    )
    m = run(src.get_market(t))
    assert m.status == "resolved" and m.outcome is True
    assert any("/historical/" in str(r.url) for r in transport.requests)


def test_multivariate_combo_skipped_and_logged(caplog):
    combo = load("kalshi/markets_mve.json")["markets"][0]
    with caplog.at_level(logging.INFO, logger="consensus_engine.marketdata"):
        assert parse_market(combo) is None
    assert "multivariate" in caplog.text


def test_list_open_binary_follows_cursor():
    page1, page2 = load("kalshi/events_open_page1.json"), load("kalshi/events_open_page2.json")

    def events(request):
        import httpx

        return httpx.Response(200, json=page2 if request.url.params.get("cursor") else page1)

    src, transport = source({f"{P}/events": events})
    markets = run(src.list_open_binary(max_pages=2))
    assert len(transport.requests) == 2
    assert transport.requests[1].url.params["cursor"] == page1["cursor"]
    expected = sum(len(e.get("markets") or []) for e in page1["events"] + page2["events"])
    assert 0 < len(markets) <= expected
    assert all(m.status == "open" for m in markets)


def test_search_matches_series_then_loads_events():
    src, transport = source(
        {
            f"{P}/series": "kalshi/series.json",
            (
                f"{P}/events",
                frozenset({("series_ticker", "KXEARNINGSMENTIONPLTR")}),
            ): "kalshi/events_series_pltr_mention.json",
            f"{P}/events": {"events": [], "cursor": ""},
        }
    )
    results = run(src.search("palantir earnings mention"))
    assert results and all("Palantir" in (m.event_title + m.title) for m in results)
    assert results[0].event_title.startswith("What will Palantir say")


def test_price_history_from_candlesticks():
    series = "KXEARNINGSMENTIONPLTR"
    src, _ = source(
        {
            f"{P}/markets/{TICKER}": "kalshi/market.json",
            f"{P}/events/{EVENT}": "kalshi/event.json",
            f"{P}/series/{series}/markets/{TICKER}/candlesticks": "kalshi/candlesticks.json",
        }
    )
    hist = run(src.price_history(TICKER, datetime(2026, 10, 7, tzinfo=UTC), NOW))
    assert len(hist) == len(load("kalshi/candlesticks.json")["candlesticks"])
    assert all(q.probability is None or 0 <= q.probability <= 1 for q in hist)
    assert hist == sorted(hist, key=lambda q: q.timestamp)

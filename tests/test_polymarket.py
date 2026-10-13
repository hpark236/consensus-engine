"""PolymarketSource against recorded real Gamma and CLOB responses. No network."""

import asyncio
import json
import logging
from datetime import UTC, datetime

import pytest

from consensus_engine.marketdata.http import ReadOnlyHTTP
from consensus_engine.marketdata.polymarket import (
    CLOB_URL,
    GAMMA_URL,
    PolymarketSource,
    json_list,
    parse_market,
)

from .marketdata_helpers import FixtureTransport, load, no_sleep

MARKET = load("polymarket/market.json")
MID = MARKET["id"]
NOW = datetime(2026, 10, 14, 12, tzinfo=UTC)


def source(gamma_routes, clob_routes=None):
    g, c = FixtureTransport(gamma_routes), FixtureTransport(clob_routes or {})
    src = PolymarketSource(
        ReadOnlyHTTP(GAMMA_URL, transport=g, sleep=no_sleep),
        ReadOnlyHTTP(CLOB_URL, transport=c, sleep=no_sleep),
        clock=lambda: NOW,
    )
    return src, g, c


def run(coro):
    return asyncio.run(coro)


def test_json_in_json_fields_are_decoded():
    assert isinstance(MARKET["outcomes"], str)  # the real payload really is a string
    assert json_list(MARKET["outcomes"]) == ["Yes", "No"]
    assert len(json_list(MARKET["clobTokenIds"])) == 2
    assert json_list(["a"]) == ["a"] and json_list(None) == []
    with pytest.raises(ValueError):
        json_list('{"not": "a list"}')


def test_parse_open_market():
    m = parse_market(MARKET)
    assert m.source == "polymarket" and m.id == MID and m.status == "open"
    assert m.meta["yes_token_id"] == json_list(MARKET["clobTokenIds"])[0]
    assert m.resolution_criteria.startswith("This market will resolve")
    assert m.close_date.year == 2026


def test_parse_resolved_market():
    resolved = load("polymarket/markets_resolved.json")[0]
    m = parse_market(resolved)
    assert m.status == "resolved" and m.outcome is False  # outcomePrices ["0", "1"]
    assert m.multi_outcome  # negRisk event member


def test_two_outcome_named_market_maps_yes_to_first_outcome():
    team = next(m for m in load("polymarket/markets_open_page.json") if "Yes" not in m["outcomes"])
    m = parse_market(team)
    assert m.yes_label == json_list(team["outcomes"])[0]
    assert f"(YES = {m.yes_label})" in m.title


def test_more_than_two_outcomes_skipped_and_logged(caplog):
    multi = {
        **MARKET,
        "outcomes": json.dumps(["A", "B", "C"]),
        "outcomePrices": '["0.2","0.3","0.5"]',
    }
    with caplog.at_level(logging.INFO, logger="consensus_engine.marketdata"):
        assert parse_market(multi) is None
    assert "3 outcomes" in caplog.text


def test_quote_uses_clob_book_and_midpoint():
    src, _, clob = source(
        {f"/markets/{MID}": "polymarket/market.json"},
        {"/book": "polymarket/book.json", "/midpoint": "polymarket/midpoint.json"},
    )
    q = run(src.get_quote(MID))
    book = load("polymarket/book.json")
    assert q.best_bid == pytest.approx(max(float(b["price"]) for b in book["bids"]))
    assert q.best_ask == pytest.approx(min(float(a["price"]) for a in book["asks"]))
    assert q.midpoint == pytest.approx(float(load("polymarket/midpoint.json")["mid"]))
    assert q.liquidity_usd == pytest.approx(MARKET["liquidityNum"])
    assert q.timestamp == NOW
    token = json_list(MARKET["clobTokenIds"])[0]
    assert all(r.url.params["token_id"] == token for r in clob.requests)


def test_price_history():
    src, _, _ = source(
        {f"/markets/{MID}": "polymarket/market.json"},
        {"/prices-history": "polymarket/prices_history.json"},
    )
    hist = run(src.price_history(MID, datetime(2026, 10, 12, tzinfo=UTC), NOW))
    raw = load("polymarket/prices_history.json")["history"]
    assert [q.midpoint for q in hist] == [p["p"] for p in raw]


def test_search_flattens_events():
    src, _, _ = source({"/public-search": "polymarket/public_search.json"})
    results = run(src.search("palantir"))
    assert results and all(m.status == "open" for m in results)
    assert all("palantir" in (m.title + m.event_title).lower() for m in results)
    assert all(m.url and m.url.startswith("https://polymarket.com/event/") for m in results)


def test_list_open_binary_offset_pagination():
    page = load("polymarket/markets_open_page.json")
    src, gamma, _ = source({"/markets": page})
    markets = run(src.list_open_binary(max_pages=3, page_size=len(page)))
    offsets = [r.url.params["offset"] for r in gamma.requests]
    assert offsets == ["0", str(len(page)), str(2 * len(page))]
    assert len(markets) == 3 * len(page)

"""Polymarket vs Kalshi cross-venue comparison: matching, edges, book walking, CLI (no network)."""

import asyncio
import json

import pytest

from consensus_engine import cli_marketdata as md
from consensus_engine.cli import EXIT_OK, main
from consensus_engine.marketdata.crossvenue import (
    CrossVenueFetcher,
    EventPair,
    Outcome,
    PairFile,
    compare_all,
    kalshi_fee,
    kalshi_outcomes,
    match_outcomes,
    name_tokens,
    names_match,
    party_code,
    polymarket_outcomes,
    prefix_match,
    top_edge,
    walk_books,
)
from consensus_engine.marketdata.http import ReadOnlyHTTP
from consensus_engine.marketdata.kalshi import BASE_URL
from consensus_engine.marketdata.polymarket import CLOB_URL, GAMMA_URL
from consensus_engine.store import Store

from .marketdata_helpers import FixtureTransport, no_sleep

KP = "/trade-api/v2"


def o(source, market_id, label, bid=None, ask=None, party=None, token=""):
    return Outcome(source, market_id, label, party, bid, ask, token=token)


# ---------------------------------------------------------------- matching


def test_name_tokens_strip_tags_titles_and_nicknames():
    assert name_tokens("Sen. Dan Sullivan") == ("dan", "sullivan")
    assert name_tokens("N’Kiyla “Jasmine” Thomas (D)") == ("n'kiyla", "thomas")
    assert name_tokens("Ousmane Dembélé") == ("ousmane", "dembele")
    assert name_tokens("Donald Trump Jr.") == ("donald", "trump", "jr")


@pytest.mark.parametrize(
    "a,b,ok",
    [
        ("James Byrd", "James W. Byrd (D)", True),
        ("Larry E. Marker", "Larry Marker (R)", True),
        ("Darline Graham", "Darline Graham Nordone (R)", True),
        ("Stephen A. Smith", "Stephen Smith", True),
        ("1949 / Fatherland", "Fatherland", True),
        ("James", "James Talarico", False),  # a bare first name never matches
        ("Mike Rogers", "Mike Collins", False),
    ],
)
def test_names_match(a, b, ok):
    assert names_match(a, b) is ok


def test_party_codes():
    assert party_code("Jon Ossoff (D) ") == "D"
    assert party_code("Democratic Party") == "D"
    assert party_code("Independent") == "I"
    assert party_code("Ken Paxton", "R") == "R"
    assert party_code("Ken Paxton", "OSB") is None


def test_prefix_match_for_city_labels():
    assert prefix_match("Atlanta", "Atlanta Hawks")
    assert prefix_match("Los Angeles C", "Los Angeles Clippers")
    assert not prefix_match("Los Angeles C", "Los Angeles Lakers")


def test_match_prefers_exact_names_and_skips_ambiguity():
    pair = EventPair(id="x", kalshi="K", polymarket="p")
    ks = [o("kalshi", "K-DJT", "Donald J. Trump"), o("kalshi", "K-DJTJR", "Donald J. Trump Jr.")]
    ps = [o("polymarket", "1", "Donald Trump"), o("polymarket", "2", "Donald Trump Jr.")]
    matched, kl, pl = match_outcomes(pair, ks, ps)
    assert [(k.market_id, p.market_id) for k, p in matched] == [("K-DJT", "1"), ("K-DJTJR", "2")]
    assert not kl and not pl


def test_match_by_party_when_one_side_is_a_party_label():
    pair = EventPair(id="x", kalshi="K", polymarket="p")
    ks = [o("kalshi", "S-D", "David Roth", party="D"), o("kalshi", "S-R", "Jim Risch", party="R")]
    ps = [o("polymarket", "1", "Democrat", party="D"), o("polymarket", "2", "Jim Risch (R)")]
    matched, _, _ = match_outcomes(pair, ks, ps)
    assert {(k.market_id, p.market_id) for k, p in matched} == {("S-D", "1"), ("S-R", "2")}


def test_explicit_outcome_map_and_aliases():
    fed = EventPair(id="f", kalshi="K", polymarket="p", outcomes={"H0": "No change"})
    ks = [o("kalshi", "KXFED-26OCT-H0", "Fed maintains rate"), o("kalshi", "KXFED-26OCT-H25", "x")]
    ps = [o("polymarket", "1", "No change"), o("polymarket", "2", "25 bps increase")]
    matched, kl, pl = match_outcomes(fed, ks, ps)
    assert [(k.market_id, p.market_id) for k, p in matched] == [("KXFED-26OCT-H0", "1")]
    assert len(kl) == len(pl) == 1

    ne = EventPair(id="n", kalshi="K", polymarket="p", aliases={"Dan Osborn": "Independent"})
    matched, _, _ = match_outcomes(
        ne, [o("kalshi", "S-OSB", "Dan Osborn")], [o("polymarket", "9", "Independent")]
    )
    assert matched[0][1].market_id == "9"


# ---------------------------------------------------------------- edges and books


def test_kalshi_fee_formula():
    assert kalshi_fee(0.5) == pytest.approx(0.0175)
    assert kalshi_fee(0.93) == pytest.approx(0.07 * 0.93 * 0.07)


def test_top_edge_after_fees():
    k = o("kalshi", "K", "Hold", bid=0.92, ask=0.93)
    p = o("polymarket", "P", "No change", bid=0.94, ask=0.95)
    e = top_edge(k, p, poly_fee_rate=0.0)
    assert e.buy_on == "kalshi"
    assert e.gross == pytest.approx(0.01)
    assert e.net == pytest.approx(0.01 - kalshi_fee(0.93))

    # a 1c cross at 0.66 is eaten by Kalshi's fee (1.57c)
    k = o("kalshi", "K", "D", bid=0.65, ask=0.66)
    p = o("polymarket", "P", "D", bid=0.67, ask=0.68)
    assert top_edge(k, p, 0.0).net < 0

    # overlapping books: no edge at all
    k, p = o("kalshi", "K", "x", 0.40, 0.42), o("polymarket", "P", "x", 0.41, 0.43)
    assert top_edge(k, p, 0.0) is None


def test_walk_books_stops_when_marginal_edge_turns_negative():
    asks = [(0.93, 100.0), (0.94, 500.0)]  # buy YES on Kalshi
    bids = [(0.95, 60.0), (0.94, 1000.0)]  # sell YES on Polymarket
    size, profit = walk_books(asks, bids, "kalshi", "polymarket", 0.0)
    e1 = 0.95 - 0.93 - kalshi_fee(0.93)
    e2 = 0.94 - 0.93 - kalshi_fee(0.93)
    assert size == pytest.approx(100.0)  # 0.94 vs 0.94 has no edge
    assert profit == pytest.approx(60 * e1 + 40 * e2)


def test_outcome_parsers_use_venue_fields():
    k = kalshi_outcomes(
        {
            "markets": [
                {
                    "ticker": "SENATETX-26-D",
                    "status": "active",
                    "yes_sub_title": "James Talarico",
                    "yes_bid_dollars": "0.6300",
                    "yes_ask_dollars": "0.6400",
                    "expected_expiration_time": "2027-01-04T15:00:00Z",
                },
                {"ticker": "X-MVE", "status": "active", "mve_collection_ticker": "C"},
            ]
        }
    )
    assert len(k) == 1 and k[0].party == "D" and k[0].mid == pytest.approx(0.635)
    p = polymarket_outcomes(
        {
            "markets": [
                {
                    "id": 630963,
                    "groupItemTitle": "James Talarico (D)",
                    "outcomes": '["Yes", "No"]',
                    "clobTokenIds": '["111", "222"]',
                    "bestBid": 0.62,
                    "bestAsk": 0.63,
                    "endDate": "2026-11-04T04:59:00Z",
                },
                {"id": 1, "closed": True, "outcomes": '["Yes", "No"]'},
            ]
        }
    )
    assert len(p) == 1 and p[0].token == "111" and p[0].party == "D"


# ---------------------------------------------------------------- end to end (fixtures)

K_EVENT = {
    "event": {"event_ticker": "KXFED-26OCT", "title": "Fed decision in Oct 2026?"},
    "markets": [
        {
            "ticker": "KXFED-26OCT-H0",
            "status": "active",
            "yes_sub_title": "Fed maintains rate",
            "yes_bid_dollars": "0.9200",
            "yes_ask_dollars": "0.9300",
            "expected_expiration_time": "2026-10-28T18:05:00Z",
        },
        {
            "ticker": "KXFED-26OCT-H25",
            "status": "active",
            "yes_sub_title": "Hike 25bps",
            "yes_bid_dollars": "0.0600",
            "yes_ask_dollars": "0.0700",
            "expected_expiration_time": "2026-10-28T18:05:00Z",
        },
    ],
}
P_EVENT = [
    {
        "slug": "fed-october",
        "title": "Fed Decision in October?",
        "markets": [
            {
                "id": "1",
                "groupItemTitle": "No change",
                "outcomes": '["Yes", "No"]',
                "clobTokenIds": '["tok-hold", "n1"]',
                "bestBid": 0.94,
                "bestAsk": 0.95,
                "endDate": "2026-10-29T03:59:00Z",
            },
            {
                "id": "2",
                "groupItemTitle": "25 bps increase",
                "outcomes": '["Yes", "No"]',
                "clobTokenIds": '["tok-hike", "n2"]',
                "bestBid": 0.04,
                "bestAsk": 0.05,
                "endDate": "2026-10-29T03:59:00Z",
            },
        ],
    }
]
BOOKS = {
    "tok-hold": {
        "bids": [{"price": "0.93", "size": "5000"}, {"price": "0.94", "size": "300"}],
        "asks": [{"price": "0.95", "size": "800"}],
    },
    "tok-hike": {
        "bids": [{"price": "0.04", "size": "900"}],
        "asks": [{"price": "0.05", "size": "700"}],
    },
}
K_BOOKS = {
    "KXFED-26OCT-H0": {
        "orderbook_fp": {
            "yes_dollars": [["0.9100", "50"], ["0.9200", "70"]],
            "no_dollars": [["0.0600", "1000"], ["0.0700", "200"]],
        }
    },
    "KXFED-26OCT-H25": {
        "orderbook_fp": {"yes_dollars": [["0.0600", "400"]], "no_dollars": [["0.9300", "80"]]}
    },
}

PAIRS = PairFile(
    pairs=[
        EventPair(
            id="fed",
            group="fed",
            kalshi="KXFED-26OCT",
            polymarket="fed-october",
            outcomes={"H0": "No change", "H25": "25 bps increase"},
        )
    ]
)


def make_fetcher():
    import httpx

    def book(request):
        return httpx.Response(200, json=BOOKS[request.url.params["token_id"]])

    def kbook(request):
        return httpx.Response(200, json=K_BOOKS[request.url.path.split("/")[-2]])

    kalshi = FixtureTransport(
        {
            f"{KP}/events/KXFED-26OCT": K_EVENT,
            f"{KP}/markets/KXFED-26OCT-H0/orderbook": kbook,
            f"{KP}/markets/KXFED-26OCT-H25/orderbook": kbook,
        }
    )
    gamma = FixtureTransport({"/events": P_EVENT})
    clob = FixtureTransport({"/book": book})
    return CrossVenueFetcher(
        ReadOnlyHTTP(BASE_URL, transport=kalshi, sleep=no_sleep),
        ReadOnlyHTTP(GAMMA_URL, transport=gamma, sleep=no_sleep),
        ReadOnlyHTTP(CLOB_URL, transport=clob, sleep=no_sleep),
    )


def test_compare_all_end_to_end():
    async def go():
        fetcher = make_fetcher()
        try:
            return await compare_all(fetcher, PAIRS)
        finally:
            await fetcher.aclose()

    report = asyncio.run(go())
    (event,) = report.events
    assert event.error is None and len(event.outcomes) == 2
    hold = next(r for r in event.outcomes if r.label == "No change")
    assert hold.gap == pytest.approx(0.945 - 0.925)
    assert hold.edge.buy_on == "kalshi"
    # walk: Kalshi asks 0.93 x200, 0.94 x1000 against Polymarket bids 0.94 x300, 0.93 x5000
    assert hold.edge.contracts == pytest.approx(200)
    assert hold.edge.profit == pytest.approx(200 * (0.01 - kalshi_fee(0.93)))
    assert hold.edge.days is not None and hold.edge.annualized is not None
    hike = next(r for r in event.outcomes if r.label == "25 bps increase")
    assert hike.edge.buy_on == "polymarket"  # Polymarket ask 0.05 < Kalshi bid 0.06
    s = report.summary()
    assert s["outcomes_compared"] == 2 and s["crossed_after_fees"] == 2
    assert s["kalshi_higher"] == 1 and s["polymarket_higher"] == 1


def test_xvenue_cli_prints_saves_quotes_and_json(tmp_path, monkeypatch, capsys):
    pairs = tmp_path / "pairs.yaml"
    pairs.write_text(json.dumps(PAIRS.model_dump()))  # JSON is valid YAML
    monkeypatch.setattr(md, "XVENUE_FACTORY", make_fetcher)
    db, out = tmp_path / "x.sqlite", tmp_path / "x.json"
    code = main(["xvenue", "--pairs", str(pairs), "--db", str(db), "--json", str(out)])
    assert code == EXIT_OK
    text = capsys.readouterr().out
    assert "CROSSED buy kalshi" in text and "stored 4 quotes" in text
    body = json.loads(out.read_text())
    assert body["summary"]["outcomes_compared"] == 2
    assert len(Store(db).quotes("kalshi", "KXFED-26OCT-H0")) == 1


def test_annualized_uses_capital_and_days():
    from consensus_engine.marketdata.crossvenue import Edge

    e = Edge("kalshi", gross=0.01, net=0.005, days=4.0)
    assert e.annualized == pytest.approx(0.005 / 0.995 * 365 / 4)
    assert Edge("kalshi", 0.01, -0.001, days=4.0).annualized is None


def test_xvenue_endpoint_caches_and_stores(tmp_path, config_dir):
    import shutil

    from .test_server import make_client

    cfg = tmp_path / "config"
    shutil.copytree(config_dir, cfg)
    (cfg / "crossvenue.yaml").write_text(json.dumps(PAIRS.model_dump()))
    calls = []

    def factory():
        calls.append(1)
        return make_fetcher()

    client = make_client(tmp_path, cfg, fetchers=factory, password="pw")
    assert client.get("/api/xvenue").status_code == 401
    auth = {"Authorization": "Bearer pw"}
    body = client.get("/api/xvenue", headers=auth).json()
    assert body["summary"]["outcomes_compared"] == 2
    assert body["events"][0]["outcomes"][0]["edge"]["buy_on"] in ("kalshi", "polymarket")
    client.get("/api/xvenue", headers=auth)
    assert len(calls) == 1  # second call inside the TTL reuses the report
    assert len(Store(tmp_path / "live.sqlite").quotes("polymarket", "1")) == 1

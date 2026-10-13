"""Record real read-only API responses as test fixtures. The ONLY code that hits the network.

Run once by hand: uv run python scripts/record_fixtures.py
Public GET endpoints only; no auth, no keys. Large arrays are trimmed (still real data).
"""

import json
import time
from pathlib import Path

import httpx

K = "https://api.elections.kalshi.com/trade-api/v2"
G = "https://gamma-api.polymarket.com"
C = "https://clob.polymarket.com"
OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


def save(rel: str, data) -> None:
    path = OUT / rel
    path.write_text(json.dumps(data, indent=1, sort_keys=True))
    print(f"wrote {path.relative_to(OUT.parent.parent)}")


def main() -> None:
    c = httpx.Client(timeout=60)
    get = lambda url, **p: c.get(url, params=p).raise_for_status().json()  # noqa: E731
    now = int(time.time())

    # Kalshi: series list (trimmed to Palantir/CPI/earnings series + 20 others)
    series = get(f"{K}/series")["series"]
    keep = [
        s
        for s in series
        if any(w in (s["title"] + s["ticker"]).lower() for w in ("palantir", "pltr", "cpi"))
    ]
    save("kalshi/series.json", {"series": keep + series[:20]})
    events = get(
        f"{K}/events",
        series_ticker="KXEARNINGSMENTIONPLTR",
        status="open",
        with_nested_markets="true",
    )
    save("kalshi/events_series_pltr_mention.json", events)
    ticker = events["events"][0]["markets"][0]["ticker"]
    event_ticker = events["events"][0]["event_ticker"]
    save("kalshi/market.json", get(f"{K}/markets/{ticker}"))
    save("kalshi/event.json", get(f"{K}/events/{event_ticker}"))
    save("kalshi/orderbook.json", get(f"{K}/markets/{ticker}/orderbook", depth=5))
    save(
        "kalshi/candlesticks.json",
        get(
            f"{K}/series/KXEARNINGSMENTIONPLTR/markets/{ticker}/candlesticks",
            start_ts=now - 86400 * 7,
            end_ts=now,
            period_interval=60,
        ),
    )
    p1 = get(f"{K}/events", status="open", limit=3, with_nested_markets="true")
    save("kalshi/events_open_page1.json", p1)
    save(
        "kalshi/events_open_page2.json",
        get(f"{K}/events", status="open", limit=3, with_nested_markets="true", cursor=p1["cursor"]),
    )
    settled_ev = get(
        f"{K}/events", series_ticker="KXEARNINGSMENTIONPLTR", status="settled", limit=1
    )["events"][0]
    save(
        "kalshi/markets_settled.json",
        get(f"{K}/historical/markets", event_ticker=settled_ev["event_ticker"], limit=3),
    )
    mve = get(f"{K}/markets", status="open", limit=1)  # multivariate combo, must be skipped
    save("kalshi/markets_mve.json", mve)

    # Polymarket
    save(
        "polymarket/public_search.json",
        get(f"{G}/public-search", q="palantir", limit_per_type=5, events_status="active"),
    )
    open_page = get(
        f"{G}/markets",
        limit=5,
        active="true",
        closed="false",
        order="volume24hr",
        ascending="false",
    )
    save("polymarket/markets_open_page.json", open_page)
    m = open_page[0]
    save("polymarket/market.json", get(f"{G}/markets/{m['id']}"))
    tok = json.loads(m["clobTokenIds"])[0]
    book = get(f"{C}/book", token_id=tok)
    book["bids"], book["asks"] = book["bids"][-5:], book["asks"][-5:]
    save("polymarket/book.json", book)
    save("polymarket/midpoint.json", get(f"{C}/midpoint", token_id=tok))
    save(
        "polymarket/prices_history.json",
        get(f"{C}/prices-history", market=tok, startTs=now - 86400 * 2, endTs=now, fidelity=360),
    )
    save(
        "polymarket/markets_resolved.json",
        get(f"{G}/markets", limit=3, closed="true", order="endDate", ascending="false"),
    )


if __name__ == "__main__":
    main()

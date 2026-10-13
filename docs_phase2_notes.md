# Phase 2 notes: API findings (2026-10-14), approved design, build status

Approved defaults: multi-outcome event constituents included as binary with a multi_outcome tag
(>2-outcome markets skipped + logged); deep = Polymarket liquidity >= $50k or Kalshi OI >= 50k
contracts; divergence flag >= 0.10; external quotes > 6h from a forecast are not scored.

## Kalshi (https://api.elections.kalshi.com/trade-api/v2, public GET, no auth)
- No search endpoint (/search is 404). Search = GET /series (~15k, one call, cache 6h), match
  query tokens on title/ticker/tags, then /events?series_ticker=X&status=open&with_nested_markets=true.
- >8000 open events; cursor pagination via `cursor`.
- Prices are now strings in dollars: yes_bid_dollars, yes_ask_dollars, last_price_dollars;
  sizes *_fp (open_interest_fp, volume_fp). Legacy cents ints (yes_bid, ...) may appear: handle both.
- Skip multivariate combos: markets with `mve_collection_ticker` (they flood /markets?status=open).
- Event: mutually_exclusive, series_ticker, title, sub_title. Market: rules_primary/secondary,
  close_time, status (active / finalized ...), result "yes"/"no".
- Orderbook: {"orderbook_fp": {"yes_dollars": [[price, size]...], "no_dollars": [...]}}, ascending;
  best yes ask = 1 - best no bid.
- Candlesticks: /series/{series}/markets/{ticker}/candlesticks?start_ts&end_ts&period_interval
  -> price.close_dollars, yes_bid/yes_ask close_dollars, open_interest_fp, volume_fp.

## Polymarket
- Gamma /public-search?q=&limit_per_type=&events_status=active -> {events:[{markets:[...]}]}.
- Gamma /markets (offset pagination, order=volume24hr) and /markets/{id}. outcomes, outcomePrices,
  clobTokenIds are JSON strings inside JSON. bestBid/bestAsk/spread/liquidityNum/volumeNum floats.
  negRisk = part of a multi-outcome event. Resolved: closed=true, umaResolutionStatus "resolved",
  outcomePrices ["1","0"] / ["0","1"].
- CLOB /book?token_id -> bids ascending, asks descending (use max/min); /midpoint -> {"mid": "0.99"};
  /prices-history?market=<token>&startTs&endTs&fidelity -> {"history":[{"t","p"}]}.

## Note for the PLTR example question
Neither venue lists a "PLTR Q3 EPS beat" market. Nearest: Kalshi KXEARNINGSMENTIONPLTR (earnings
call mentions), KXPLTR (customer counts); Polymarket weekly PLTR price ladders. None resolves on
the same criteria, so link-search should show them and the user should decline.

## Build status
Done: fixtures recorded (scripts/record_fixtures.py). Remaining, in order: marketdata/base.py +
http.py, kalshi.py, polymarket.py, store tables (external_refs/markets/quotes, runs.mode,
external_scores), linking + link-search/link-add CLI, snapshot, market-informed mode, compare,
resolve-time external scoring, import-markets. Then the React Bits frontend (web/, Vite +
Tailwind, reads JSON from an `export-ui` CLI command; unavailable sections labelled as sample data).

"""Live Polymarket vs Kalshi comparison on events both venues list (read-only measurement).

Pairs of events come from a reviewed YAML file (config/crossvenue.yaml). Within a pair,
outcomes are matched by candidate/team name, party code or an explicit map, never by price.
For every matched outcome both order books are compared:

- gap: Polymarket midpoint minus Kalshi midpoint.
- outside spread: each venue's midpoint lies outside the other's bid/ask interval, so the
  venues disagree by more than their own spreads.
- crossed: one venue's best bid is above the other's best ask. Buying YES on the cheap venue
  and NO on the rich one locks in a payout of 1 per contract if the two markets resolve
  identically. The edge is reported after Kalshi's taker fee (Polymarket's fee rate is a
  setting, 0 on the markets checked in October 2026), the executable size comes from walking
  both books, and the annualised return divides the edge by the capital tied up (1 - net edge
  per contract) until the later of the two scheduled settlement dates. This is a measurement
  of price consistency: nothing here places an order, and the figures ignore transfer costs,
  margin and resolution-rule risk.
"""

from __future__ import annotations

import asyncio
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from consensus_engine.marketdata.base import parse_time, to_float
from consensus_engine.marketdata.http import MarketDataError, ReadOnlyHTTP
from consensus_engine.marketdata.kalshi import BASE_URL as KALSHI_URL
from consensus_engine.marketdata.models import ExternalQuote, top_of_book
from consensus_engine.marketdata.polymarket import CLOB_URL, GAMMA_URL, json_list
from consensus_engine.models import utcnow

KALSHI_FEE_RATE = 0.07  # taker fee per contract = rate * P * (1 - P), rounded up per order


# ---------------------------------------------------------------- pair file


class EventPair(BaseModel):
    id: str
    group: str = "other"
    kalshi: str  # Kalshi event ticker
    polymarket: str  # Polymarket event slug
    # Explicit outcome map, Kalshi market-ticker suffix -> Polymarket groupItemTitle. When set,
    # only these outcomes are compared; otherwise outcomes are matched by name / party code.
    outcomes: dict[str, str] = Field(default_factory=dict)
    # "prefix": a Kalshi label may be the start of the Polymarket one ("Atlanta" / "Atlanta
    # Hawks", "Los Angeles C" / "Los Angeles Clippers"), for team markets
    match: Literal["name", "prefix"] = "name"
    # Kalshi label -> Polymarket label for names the rules cannot pair ("Dave Bronson" /
    # "David Bronson", an independent listed by name on one venue and as "Independent" on the
    # other). Checked by hand.
    aliases: dict[str, str] = Field(default_factory=dict)
    note: str = ""


class PairFile(BaseModel):
    polymarket_fee_rate: float = 0.0
    pairs: list[EventPair]


def load_pairs(path: Path | str) -> PairFile:
    return PairFile.model_validate(yaml.safe_load(Path(path).read_text()))


# ---------------------------------------------------------------- matching

_PARTY_WORDS = {
    "d": "D", "dem": "D", "democrat": "D", "democratic": "D", "democrats": "D",
    "r": "R", "rep": "R", "gop": "R", "republican": "R", "republicans": "R",
    "i": "I", "ind": "I", "independent": "I",
}  # fmt: skip
_TITLES = {"sen", "senator", "gov", "governor", "rep", "dr", "mr", "mrs", "ms"}
_FILLER = {"party", "the", "of", "fc", "cf"}


def _ascii(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def name_tokens(label: str) -> tuple[str, ...]:
    """Lowercase name tokens without party tags, titles, initials, nicknames or punctuation."""
    text = _ascii(label).lower()
    text = re.sub(r"\([^)]*\)", " ", text)  # "(D)", "(R)"
    text = re.sub(r"[\"“”][^\"“”]*[\"“”]", " ", text)  # “Jasmine”
    words = re.findall(r"[a-z0-9]+(?:['’][a-z]+)?", text.replace("’", "'"))
    return tuple(w for w in words if w not in _TITLES and w not in _FILLER and len(w) > 1)


def prefix_match(kalshi_label: str, poly_label: str) -> bool:
    k = " ".join(re.findall(r"[a-z0-9]+", _ascii(kalshi_label).lower()))
    p = " ".join(re.findall(r"[a-z0-9]+", _ascii(poly_label).lower()))
    return bool(k) and (p == k or p.startswith(k))


def party_code(label: str, ticker_suffix: str = "") -> str | None:
    """Party from a "(D)" tag, a pure party label ("Democratic Party"), or a D/R/I suffix."""
    tag = re.search(r"\(([A-Za-z])\)", label)
    if tag and tag.group(1).lower() in _PARTY_WORDS:
        return _PARTY_WORDS[tag.group(1).lower()]
    words = [w for w in re.findall(r"[a-z]+", label.lower()) if w not in _FILLER]
    if words and all(w in _PARTY_WORDS for w in words):
        return _PARTY_WORDS[words[0]]
    if ticker_suffix.upper() in ("D", "R", "I"):
        return ticker_suffix.upper()
    return None


def is_party_label(label: str) -> bool:
    words = [w for w in re.findall(r"[a-z]+", label.lower()) if w not in _FILLER]
    return bool(words) and all(w in _PARTY_WORDS for w in words)


def names_match(a: str, b: str) -> bool:
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    (small, st), (big, bt) = sorted(((set(ta), ta), (set(tb), tb)), key=lambda x: len(x[0]))
    # every token of the shorter name appears in the longer one ("Larry Marker" / "Larry E.
    # Marker", "Oklahoma City" / "Oklahoma City Thunder"); a one-word name must be the other's
    # last word, so a bare first name never matches
    return small <= big and (len(small) >= 2 or st[0] == bt[-1])


@dataclass
class Outcome:
    """One side of a matched pair: a single binary market on one venue."""

    source: str
    market_id: str
    label: str
    party: str | None
    bid: float | None
    ask: float | None
    bid_size: float | None = None
    ask_size: float | None = None
    last: float | None = None
    volume: float | None = None
    depth: float | None = None  # Kalshi open interest (contracts) / Polymarket liquidity (USD)
    token: str = ""  # Polymarket YES token id
    settles: datetime | None = None  # Kalshi expected expiration / Polymarket end date

    @property
    def mid(self) -> float | None:
        if self.bid is not None and self.ask is not None:
            return (self.bid + self.ask) / 2
        return None

    @property
    def quoted(self) -> bool:
        return self.bid is not None or self.ask is not None


def match_outcomes(
    pair: EventPair, kalshi: list[Outcome], poly: list[Outcome]
) -> tuple[list[tuple[Outcome, Outcome]], list[Outcome], list[Outcome]]:
    """Pair outcomes one-to-one. Returns (matched, kalshi_unmatched, polymarket_unmatched)."""
    matched: list[tuple[Outcome, Outcome]] = []
    if pair.outcomes:
        by_suffix = {o.market_id.rsplit("-", 1)[-1]: o for o in kalshi}
        by_title = {o.label.strip().lower(): o for o in poly}
        for suffix, title in pair.outcomes.items():
            k, p = by_suffix.get(suffix), by_title.get(title.strip().lower())
            if k and p:
                matched.append((k, p))
    else:
        used_p: set[str] = set()
        for k in kalshi:
            free = [p for p in poly if p.market_id not in used_p]
            alias = pair.aliases.get(k.label)
            if alias is not None:
                cands = [p for p in free if p.label.strip().lower() == alias.strip().lower()]
            elif pair.match == "prefix":
                cands = [p for p in free if prefix_match(k.label, p.label)]
            else:
                cands = [p for p in free if name_tokens(p.label) == name_tokens(k.label)] or [
                    p for p in free if names_match(k.label, p.label)
                ]
            if not cands and k.party:
                # party-level outcome on either side ("Democratic Party" vs "Jon Ossoff (D)")
                cands = [
                    p
                    for p in poly
                    if p.market_id not in used_p
                    and p.party == k.party
                    and (is_party_label(p.label) or is_party_label(k.label))
                ]
            if len(cands) == 1:
                matched.append((k, cands[0]))
                used_p.add(cands[0].market_id)
    mk = {k.market_id for k, _ in matched}
    mp = {p.market_id for _, p in matched}
    return (
        matched,
        [k for k in kalshi if k.market_id not in mk],
        [p for p in poly if p.market_id not in mp],
    )


# ---------------------------------------------------------------- metrics


def kalshi_fee(price: float) -> float:
    return KALSHI_FEE_RATE * price * (1 - price)


@dataclass
class Edge:
    """Buy YES on `buy_on` at its ask and NO on the other venue (i.e. sell YES at its bid)."""

    buy_on: str
    gross: float  # rich bid - cheap ask, per contract
    net: float  # after fees at the top of book, per contract
    contracts: float = 0.0  # executable size while the marginal net edge stays positive
    profit: float = 0.0  # summed net edge over that size, in USD
    days: float | None = None  # until the later scheduled settlement of the two legs

    @property
    def annualized(self) -> float | None:
        """Simple annualised return on capital at the top of book."""
        if self.days is None or self.net <= 0:
            return None
        return self.net / (1 - self.net) * 365 / max(self.days, 1.0)


def top_edge(k: Outcome, p: Outcome, poly_fee_rate: float) -> Edge | None:
    """Best crossing at the top of the two books, if any."""
    best = None
    for buy, sell in ((k, p), (p, k)):
        if buy.ask is None or sell.bid is None or sell.bid <= buy.ask:
            continue
        fees = _fee(buy.source, buy.ask, poly_fee_rate) + _fee(sell.source, sell.bid, poly_fee_rate)
        e = Edge(buy.source, sell.bid - buy.ask, sell.bid - buy.ask - fees)
        if best is None or e.gross > best.gross:
            best = e
    return best


def _fee(source: str, price: float, poly_fee_rate: float) -> float:
    if source == "kalshi":
        return kalshi_fee(price)
    return poly_fee_rate * price * (1 - price)


def walk_books(
    asks: list[tuple[float, float]],
    bids: list[tuple[float, float]],
    buy_source: str,
    sell_source: str,
    poly_fee_rate: float,
) -> tuple[float, float]:
    """Contracts and USD profit from buying up `asks` (cheapest first) against `bids` (richest
    first) while the per-contract edge after fees stays positive."""
    asks = sorted(asks)
    bids = sorted(bids, reverse=True)
    i = j = 0
    a_left = asks[0][1] if asks else 0.0
    b_left = bids[0][1] if bids else 0.0
    size = profit = 0.0
    while i < len(asks) and j < len(bids):
        a, b = asks[i][0], bids[j][0]
        edge = b - a - _fee(buy_source, a, poly_fee_rate) - _fee(sell_source, b, poly_fee_rate)
        if edge <= 0:
            break
        q = min(a_left, b_left)
        size += q
        profit += q * edge
        a_left -= q
        b_left -= q
        if a_left <= 1e-9:
            i += 1
            a_left = asks[i][1] if i < len(asks) else 0.0
        if b_left <= 1e-9:
            j += 1
            b_left = bids[j][1] if j < len(bids) else 0.0
    return size, profit


@dataclass
class OutcomeComparison:
    label: str
    kalshi: Outcome
    polymarket: Outcome
    edge: Edge | None = None

    @property
    def gap(self) -> float | None:
        if self.kalshi.mid is None or self.polymarket.mid is None:
            return None
        return self.polymarket.mid - self.kalshi.mid

    @property
    def outside_spread(self) -> bool:
        """Each venue's midpoint lies outside the other venue's bid/ask interval."""
        k, p = self.kalshi, self.polymarket
        if k.mid is None or p.mid is None:
            return False
        return not (k.bid <= p.mid <= k.ask) and not (p.bid <= k.mid <= p.ask)  # type: ignore[operator]


@dataclass
class EventComparison:
    pair: EventPair
    title: str = ""
    kalshi_title: str = ""
    observed_at: datetime | None = None
    outcomes: list[OutcomeComparison] = field(default_factory=list)
    kalshi_unmatched: list[str] = field(default_factory=list)
    polymarket_unmatched: list[str] = field(default_factory=list)
    kalshi_sum_mid: float | None = None  # sum of midpoints over all quoted outcomes
    polymarket_sum_mid: float | None = None
    error: str | None = None


@dataclass
class CrossVenueReport:
    observed_at: datetime
    events: list[EventComparison]
    polymarket_fee_rate: float

    @property
    def compared(self) -> list[OutcomeComparison]:
        return [o for e in self.events for o in e.outcomes if o.gap is not None]

    def summary(self) -> dict[str, Any]:
        rows = self.compared
        gaps = sorted(abs(o.gap) for o in rows)  # type: ignore[arg-type]
        crossed = [o for o in rows if o.edge and o.edge.net > 0]
        worth = [
            o
            for o in crossed
            if o.edge and (o.edge.annualized or 0) >= 0.05 and o.edge.profit >= 10
        ]
        return {
            "events": len(self.events),
            "events_failed": sum(1 for e in self.events if e.error),
            "outcomes_compared": len(rows),
            "mean_abs_gap": sum(gaps) / len(gaps) if gaps else None,
            "median_abs_gap": _median(gaps),
            "p90_abs_gap": gaps[int(0.9 * (len(gaps) - 1))] if gaps else None,
            "max_abs_gap": gaps[-1] if gaps else None,
            "outside_spread": sum(1 for o in rows if o.outside_spread),
            "crossed_gross": sum(1 for o in rows if o.edge),
            "crossed_after_fees": len(crossed),
            "executable_profit_usd": sum(o.edge.profit for o in crossed if o.edge),
            # crossings worth tying capital up for: at least 5%/yr and $10 at current depth
            "crossed_material": len(worth),
            "material_profit_usd": sum(o.edge.profit for o in worth if o.edge),
            "polymarket_higher": sum(1 for o in rows if (o.gap or 0) > 0),
            "kalshi_higher": sum(1 for o in rows if (o.gap or 0) < 0),
            "mean_gap_by_price": self.gap_by_price(),
        }

    def gap_by_price(self) -> list[dict[str, Any]]:
        """Mean signed gap (Polymarket minus Kalshi) by price band of the average midpoint."""
        bands = [(0.0, 0.05), (0.05, 0.2), (0.2, 0.5), (0.5, 0.8), (0.8, 0.95), (0.95, 1.0001)]
        out = []
        for lo, hi in bands:
            g = [
                o.gap
                for o in self.compared
                if lo <= ((o.kalshi.mid or 0) + (o.polymarket.mid or 0)) / 2 < hi
            ]
            mean = sum(g) / len(g) if g else None  # type: ignore[arg-type]
            out.append({"lo": lo, "hi": min(hi, 1.0), "n": len(g), "mean_gap": mean})
        return out


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


# ---------------------------------------------------------------- fetching


def kalshi_outcomes(event: dict) -> list[Outcome]:
    out = []
    for m in event.get("markets") or []:
        if m.get("status") not in ("active", "open", None) or m.get("mve_collection_ticker"):
            continue
        bid = to_float(m.get("yes_bid_dollars"))
        ask = to_float(m.get("yes_ask_dollars"))
        bid, ask, _, _ = top_of_book(bid, ask)
        label = m.get("yes_sub_title") or m.get("subtitle") or m["ticker"]
        out.append(
            Outcome(
                source="kalshi",
                market_id=m["ticker"],
                label=label,
                party=party_code(label, m["ticker"].rsplit("-", 1)[-1]),
                bid=bid,
                ask=ask,
                bid_size=to_float(m.get("yes_bid_size_fp")),
                ask_size=to_float(m.get("yes_ask_size_fp")),
                last=to_float(m.get("last_price_dollars")),
                volume=to_float(m.get("volume_fp")),
                depth=to_float(m.get("open_interest_fp")),
                settles=parse_time(m.get("expected_expiration_time") or m.get("close_time")),
            )
        )
    return out


def polymarket_outcomes(event: dict) -> list[Outcome]:
    out = []
    for m in event.get("markets") or []:
        if m.get("closed") or not m.get("active", True):
            continue
        outcomes = json_list(m.get("outcomes"))
        if len(outcomes) != 2:
            continue
        tokens = json_list(m.get("clobTokenIds"))
        yes_idx = outcomes.index("Yes") if "Yes" in outcomes else 0
        bid, ask, _, _ = top_of_book(to_float(m.get("bestBid")), to_float(m.get("bestAsk")))
        label = (m.get("groupItemTitle") or m.get("question") or str(m["id"])).strip()
        out.append(
            Outcome(
                source="polymarket",
                market_id=str(m["id"]),
                label=label,
                party=party_code(label),
                bid=bid,
                ask=ask,
                last=to_float(m.get("lastTradePrice")),
                volume=to_float(m.get("volumeNum")),
                depth=to_float(m.get("liquidityNum")),
                token=str(tokens[yes_idx]) if len(tokens) == 2 else "",
                settles=parse_time(m.get("endDate")),
            )
        )
    return out


class CrossVenueFetcher:
    """Raw read-only access to the endpoints the comparison needs."""

    def __init__(
        self,
        kalshi: ReadOnlyHTTP | None = None,
        gamma: ReadOnlyHTTP | None = None,
        clob: ReadOnlyHTTP | None = None,
    ) -> None:
        # Well under the published public limits (Kalshi basic tier 20 reads/s; Polymarket Gamma
        # /events 50/s, CLOB /book 150/s), so a full pass over ~80 pairs takes seconds.
        self.kalshi = kalshi or ReadOnlyHTTP(KALSHI_URL, rps=15)
        self.gamma = gamma or ReadOnlyHTTP(GAMMA_URL, rps=15)
        self.clob = clob or ReadOnlyHTTP(CLOB_URL, rps=30)

    async def aclose(self) -> None:
        for h in (self.kalshi, self.gamma, self.clob):
            await h.aclose()

    async def kalshi_event(self, ticker: str) -> dict:
        body = await self.kalshi.get_json(f"/events/{ticker}", {"with_nested_markets": "true"})
        event = dict(body.get("event") or {})
        event["markets"] = body.get("markets") or event.get("markets") or []
        return event

    async def polymarket_event(self, slug: str) -> dict:
        rows = await self.gamma.get_json("/events", {"slug": slug})
        if not rows:
            raise MarketDataError(f"polymarket event {slug} not found")
        return rows[0]

    async def polymarket_book(self, token: str) -> tuple[list, list]:
        book = await self.clob.get_json("/book", {"token_id": token})
        bids = [(float(x["price"]), float(x["size"])) for x in book.get("bids") or []]
        asks = [(float(x["price"]), float(x["size"])) for x in book.get("asks") or []]
        return bids, asks

    async def kalshi_book(self, ticker: str) -> tuple[list, list]:
        """YES bids and YES asks (from NO bids) with sizes, in contracts."""
        body = await self.kalshi.get_json(f"/markets/{ticker}/orderbook", {"depth": 50})
        book = body.get("orderbook_fp") or {}
        bids = [(float(p), float(s)) for p, s in book.get("yes_dollars") or []]
        asks = [(round(1 - float(p), 6), float(s)) for p, s in book.get("no_dollars") or []]
        return bids, asks


async def refresh_polymarket_top(fetcher: CrossVenueFetcher, o: Outcome) -> None:
    """Replace Gamma's cached top of book with the CLOB book (Gamma can lag by a few seconds)."""
    if not o.token:
        return
    bids, asks = await fetcher.polymarket_book(o.token)
    best_bid = max(bids, default=None)
    best_ask = min(asks, default=None)
    bid, ask, _, _ = top_of_book(
        best_bid[0] if best_bid else None, best_ask[0] if best_ask else None
    )
    o.bid, o.ask = bid, ask
    o.bid_size = best_bid[1] if best_bid else None
    o.ask_size = best_ask[1] if best_ask else None


async def compare_pair(
    fetcher: CrossVenueFetcher, pair: EventPair, poly_fee_rate: float, *, use_clob: bool = True
) -> EventComparison:
    result = EventComparison(pair)
    try:
        kev, pev = await asyncio.gather(
            fetcher.kalshi_event(pair.kalshi), fetcher.polymarket_event(pair.polymarket)
        )
    except MarketDataError as e:
        result.error = str(e)
        return result
    result.observed_at = utcnow()
    result.title, result.kalshi_title = pev.get("title", ""), kev.get("title", "")
    ks = [o for o in kalshi_outcomes(kev)]
    ps = [o for o in polymarket_outcomes(pev) if o.quoted or o.depth]
    matched, k_left, p_left = match_outcomes(pair, ks, ps)
    if use_clob:
        await asyncio.gather(
            *(refresh_polymarket_top(fetcher, p) for _, p in matched), return_exceptions=True
        )
    result.kalshi_unmatched = [o.label for o in k_left if o.quoted]
    result.polymarket_unmatched = [o.label for o in p_left if o.quoted]
    result.kalshi_sum_mid = _sum_mid(ks)
    result.polymarket_sum_mid = _sum_mid(ps)
    for k, p in matched:
        row = OutcomeComparison(label=p.label, kalshi=k, polymarket=p)
        row.edge = top_edge(k, p, poly_fee_rate)
        if row.edge and k.settles and p.settles:
            row.edge.days = (max(k.settles, p.settles) - result.observed_at) / timedelta(days=1)
        result.outcomes.append(row)
    await asyncio.gather(
        *(
            _size_edge(fetcher, row, poly_fee_rate)
            for row in result.outcomes
            if row.edge and row.edge.net > 0
        )
    )
    return result


def _sum_mid(xs: list[Outcome]) -> float | None:
    mids = [o.mid for o in xs if o.mid is not None]
    return sum(mids) if mids else None


async def _size_edge(fetcher: CrossVenueFetcher, row: OutcomeComparison, fee: float) -> None:
    edge = row.edge
    assert edge is not None
    try:
        kb, ka = await fetcher.kalshi_book(row.kalshi.market_id)
        pb, pa = ([], [])
        if row.polymarket.token:
            pb, pa = await fetcher.polymarket_book(row.polymarket.token)
    except MarketDataError:
        return
    if edge.buy_on == "kalshi":
        edge.contracts, edge.profit = walk_books(ka, pb, "kalshi", "polymarket", fee)
    else:
        edge.contracts, edge.profit = walk_books(pa, kb, "polymarket", "kalshi", fee)


async def compare_all(
    fetcher: CrossVenueFetcher,
    pairs: PairFile,
    *,
    only: set[str] | None = None,
    use_clob: bool = True,
    concurrency: int = 12,
) -> CrossVenueReport:
    sem = asyncio.Semaphore(concurrency)
    selected = [p for p in pairs.pairs if not only or p.id in only or p.group in only]

    async def one(p: EventPair) -> EventComparison:
        async with sem:
            return await compare_pair(fetcher, p, pairs.polymarket_fee_rate, use_clob=use_clob)

    events = await asyncio.gather(*(one(p) for p in selected))
    return CrossVenueReport(utcnow(), list(events), pairs.polymarket_fee_rate)


def report_quotes(report: CrossVenueReport) -> list[ExternalQuote]:
    """Every compared leg as an ExternalQuote, for the append-only quote table."""
    quotes = []
    for e in report.events:
        at = e.observed_at or report.observed_at
        for row in e.outcomes:
            for o in (row.kalshi, row.polymarket):
                bid, ask, mid, spread = top_of_book(o.bid, o.ask, o.last)
                quotes.append(
                    ExternalQuote(
                        source=o.source,  # type: ignore[arg-type]
                        market_id=o.market_id,
                        timestamp=at,
                        midpoint=mid,
                        best_bid=bid,
                        best_ask=ask,
                        spread=spread,
                        last_price=o.last,
                        volume=o.volume,
                        liquidity_usd=o.depth if o.source == "polymarket" else None,
                        open_interest=o.depth if o.source == "kalshi" else None,
                    )
                )
    return quotes


# ---------------------------------------------------------------- output


def _p(x: float | None) -> str:
    return "  -  " if x is None else f"{x:.3f}"


def _pp(x: float | None) -> str:
    return "   -  " if x is None else f"{x * 100:+5.1f}"


def format_report(report: CrossVenueReport, *, show_all: bool = False) -> str:
    lines = [
        f"Polymarket vs Kalshi, observed {report.observed_at:%Y-%m-%d %H:%M} UTC "
        f"(read-only; prices are YES probabilities)",
        "",
    ]
    for e in report.events:
        head = f"{e.pair.id}  [{e.pair.group}]  {e.title or e.pair.polymarket}"
        if e.error:
            lines += [head, f"  error: {e.error}", ""]
            continue
        lines.append(head)
        lines.append(
            f"  {'outcome':<30} {'kalshi bid/ask':>15} {'poly bid/ask':>15} {'gap pp':>7}  flag"
        )
        for o in sorted(e.outcomes, key=lambda r: -max(r.kalshi.mid or 0, r.polymarket.mid or 0)):
            if not show_all and max(o.kalshi.mid or 0, o.polymarket.mid or 0) < 0.02 and not o.edge:
                continue
            flag = ""
            if o.edge and o.edge.net > 0:
                ann = o.edge.annualized
                flag = (
                    f"CROSSED buy {o.edge.buy_on} +{o.edge.net * 100:.1f}c net, "
                    f"{o.edge.contracts:,.0f} contracts, ${o.edge.profit:,.0f}"
                    + (f", {ann * 100:.0f}%/yr over {o.edge.days:.0f}d" if ann is not None else "")
                )
            elif o.edge:
                flag = f"crossed {o.edge.gross * 100:.1f}c gross, fees eat it"
            elif o.outside_spread:
                flag = "mids outside each other's spread"
            lines.append(
                f"  {o.label[:30]:<30} {_p(o.kalshi.bid):>7}/{_p(o.kalshi.ask):<7} "
                f"{_p(o.polymarket.bid):>7}/{_p(o.polymarket.ask):<7} {_pp(o.gap):>7}  {flag}"
            )
        extra = []
        if e.kalshi_unmatched:
            extra.append(f"kalshi only: {', '.join(e.kalshi_unmatched[:6])}")
        if e.polymarket_unmatched:
            extra.append(f"polymarket only: {', '.join(e.polymarket_unmatched[:6])}")
        if e.pair.note:
            extra.append(f"note: {e.pair.note}")
        lines += [f"  {x}" for x in extra]
        lines.append("")
    s = report.summary()
    if s["outcomes_compared"]:
        lines += [
            "Summary",
            f"  events {s['events']} ({s['events_failed']} failed), outcomes compared "
            f"{s['outcomes_compared']}",
            f"  |gap| mean {s['mean_abs_gap'] * 100:.2f}pp, "
            f"median {s['median_abs_gap'] * 100:.2f}pp, "
            f"p90 {s['p90_abs_gap'] * 100:.2f}pp, max {s['max_abs_gap'] * 100:.2f}pp",
            f"  Polymarket higher {s['polymarket_higher']}, Kalshi higher {s['kalshi_higher']}",
            f"  mids outside the other venue's spread: {s['outside_spread']}; "
            f"books crossed: {s['crossed_gross']} "
            f"gross, {s['crossed_after_fees']} after fees "
            f"(${s['executable_profit_usd']:,.0f} executable at current depth)",
            f"  of those, >= 5%/yr and >= $10: {s['crossed_material']} "
            f"(${s['material_profit_usd']:,.0f})",
            "  mean signed gap by price band (Polymarket minus Kalshi):",
        ]
        for b in s["mean_gap_by_price"]:
            if b["n"]:
                lines.append(
                    f"    {b['lo']:.2f}-{b['hi']:.2f}  n={b['n']:<4} {b['mean_gap'] * 100:+.2f}pp"
                )
    return "\n".join(lines)


def report_json(report: CrossVenueReport) -> dict[str, Any]:
    def leg(o: Outcome) -> dict[str, Any]:
        return {
            "market_id": o.market_id,
            "label": o.label,
            "bid": o.bid,
            "ask": o.ask,
            "mid": o.mid,
            "bid_size": o.bid_size,
            "ask_size": o.ask_size,
            "depth": o.depth,
            "volume": o.volume,
        }

    def num(x: float | None) -> float | None:
        return None if x is None or math.isnan(x) else round(x, 6)

    return {
        "observed_at": report.observed_at.isoformat(),
        "polymarket_fee_rate": report.polymarket_fee_rate,
        "kalshi_fee_rate": KALSHI_FEE_RATE,
        "summary": report.summary(),
        "events": [
            {
                "id": e.pair.id,
                "group": e.pair.group,
                "title": e.title,
                "kalshi_title": e.kalshi_title,
                "kalshi_event": e.pair.kalshi,
                "polymarket_event": e.pair.polymarket,
                "note": e.pair.note,
                "error": e.error,
                "observed_at": e.observed_at.isoformat() if e.observed_at else None,
                "kalshi_sum_mid": num(e.kalshi_sum_mid),
                "polymarket_sum_mid": num(e.polymarket_sum_mid),
                "kalshi_unmatched": e.kalshi_unmatched,
                "polymarket_unmatched": e.polymarket_unmatched,
                "outcomes": [
                    {
                        "label": o.label,
                        "kalshi": leg(o.kalshi),
                        "polymarket": leg(o.polymarket),
                        "gap": num(o.gap),
                        "outside_spread": o.outside_spread,
                        "edge": None
                        if o.edge is None
                        else {
                            "buy_on": o.edge.buy_on,
                            "gross": num(o.edge.gross),
                            "net": num(o.edge.net),
                            "contracts": num(o.edge.contracts),
                            "profit_usd": num(o.edge.profit),
                            "days": num(o.edge.days),
                            "annualized": num(o.edge.annualized),
                        },
                    }
                    for o in e.outcomes
                ],
            }
            for e in report.events
        ],
    }

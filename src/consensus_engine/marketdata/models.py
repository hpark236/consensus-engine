"""Normalised views of public markets on other venues. Prices are probabilities in [0, 1]."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Source = Literal["polymarket", "kalshi"]


class ExternalMarket(BaseModel):
    source: Source
    id: str
    title: str
    resolution_criteria: str
    close_date: datetime | None = None
    status: Literal["open", "closed", "resolved"]
    outcome: bool | None = None  # set only when resolved; True means YES
    multi_outcome: bool = False  # a binary market that belongs to a multi-market event
    event_title: str = ""
    yes_label: str = "Yes"  # the outcome treated as YES (Polymarket team markets etc.)
    url: str | None = None
    meta: dict[str, str] = Field(default_factory=dict)  # venue ids: yes_token_id, series_ticker


class ExternalQuote(BaseModel):
    source: Source
    market_id: str
    timestamp: datetime  # when the price was observed
    midpoint: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    last_price: float | None = None
    volume: float | None = None  # lifetime volume: USD (Polymarket) or contracts (Kalshi)
    liquidity_usd: float | None = None  # Polymarket order book liquidity
    open_interest: float | None = None  # Kalshi open interest, contracts of $1 notional

    @property
    def probability(self) -> float | None:
        """Best single estimate of the YES probability: midpoint, else last trade."""
        return self.midpoint if self.midpoint is not None else self.last_price


def top_of_book(
    bid: float | None, ask: float | None, last: float | None = None
) -> tuple[float | None, float | None, float | None, float | None]:
    """Clean bid/ask (0 bid or 1 ask means no order) and derive (bid, ask, midpoint, spread)."""
    bid = bid if bid is not None and 0.0 < bid < 1.0 else None
    ask = ask if ask is not None and 0.0 < ask < 1.0 else None
    if bid is not None and ask is not None and ask >= bid:
        return bid, ask, (bid + ask) / 2, ask - bid
    return bid, ask, last if last is not None and 0.0 <= last <= 1.0 else None, None

"""Cross-venue search and side-by-side resolution criteria for confirming links.

Two markets with similar titles often resolve on different criteria, so nothing here saves a
link; the CLI only saves after the user confirms each one.
"""

from __future__ import annotations

import asyncio
import textwrap
from dataclasses import dataclass, field

from consensus_engine.marketdata.base import MarketDataSource
from consensus_engine.marketdata.http import MarketDataError
from consensus_engine.marketdata.models import ExternalMarket
from consensus_engine.models import Question

COL = 52


@dataclass
class SearchResults:
    markets: list[ExternalMarket] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


async def search_venues(
    sources: list[MarketDataSource], query: str, limit_per_source: int = 8
) -> SearchResults:
    async def one(src: MarketDataSource) -> tuple[str, list[ExternalMarket] | str]:
        try:
            return src.name, await src.search(query, limit=limit_per_source)
        except (MarketDataError, ValueError, KeyError) as e:
            return src.name, f"{type(e).__name__}: {e}"

    results = SearchResults()
    for name, found in await asyncio.gather(*(one(s) for s in sources)):
        if isinstance(found, str):
            results.errors[name] = found
        else:
            results.markets += found
    return results


def _wrap(text: str, width: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    for para in text.splitlines() or [""]:
        lines += textwrap.wrap(para, width) or [""]
    if len(lines) > max_lines:
        lines = [*lines[: max_lines - 1], "[...]"]
    return lines


def side_by_side(
    left_title: str, left: str, right_title: str, right: str, max_lines: int = 14
) -> str:
    l_lines = [left_title, "-" * COL, *_wrap(left, COL, max_lines)]
    r_lines = [right_title, "-" * COL, *_wrap(right, COL, max_lines)]
    n = max(len(l_lines), len(r_lines))
    l_lines += [""] * (n - len(l_lines))
    r_lines += [""] * (n - len(r_lines))
    return "\n".join(f"{a:<{COL}} | {b}" for a, b in zip(l_lines, r_lines, strict=True))


def describe(m: ExternalMarket) -> str:
    close = m.close_date.date().isoformat() if m.close_date else "unknown"
    tags = [m.status, f"closes {close}"]
    if m.multi_outcome:
        tags.append("multi-outcome event member")
    if m.yes_label != "Yes":
        tags.append(f"YES = {m.yes_label}")
    return f"[{m.source}] {m.id}\n    {m.title}\n    {', '.join(tags)}" + (
        f"\n    {m.url}" if m.url else ""
    )


def format_candidates(results: SearchResults, question: Question | None = None) -> str:
    out = []
    for i, m in enumerate(results.markets, 1):
        out.append(f"#{i} {describe(m)}")
        if question is not None:
            out.append(
                side_by_side(
                    f"OUR QUESTION ({question.id}, resolves {question.resolves_at})",
                    question.resolution_criteria,
                    f"{m.source.upper()} {m.id}",
                    m.resolution_criteria,
                )
            )
        else:
            out.append(textwrap.indent("\n".join(_wrap(m.resolution_criteria, 96, 8)), "    "))
        out.append("")
    for name, err in results.errors.items():
        out.append(f"{name}: search failed ({err})")
    if not results.markets:
        out.append("No open binary markets matched.")
    return "\n".join(out)

"""CLI handlers for read-only market data: link-search, link-add, snapshot, compare,
import-markets. Sources are built through `SOURCE_FACTORY` so tests can inject fixtures.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

from consensus_engine.config import Settings, load_config
from consensus_engine.marketdata.base import MarketDataSource
from consensus_engine.marketdata.compare import build_comparisons, format_comparison
from consensus_engine.marketdata.crossvenue import (
    CrossVenueFetcher,
    compare_all,
    format_report,
    load_pairs,
    report_json,
    report_quotes,
)
from consensus_engine.marketdata.http import HTTPCache
from consensus_engine.marketdata.importer import import_markets
from consensus_engine.marketdata.kalshi import KalshiSource
from consensus_engine.marketdata.linking import (
    describe,
    format_candidates,
    search_venues,
    side_by_side,
)
from consensus_engine.marketdata.polymarket import PolymarketSource
from consensus_engine.marketdata.snapshot import SnapshotResult, snapshot_question
from consensus_engine.models import ExternalRef
from consensus_engine.store import Store, StoreError

VENUES = ("polymarket", "kalshi")


def make_sources(
    settings: Settings, names: tuple[str, ...] = VENUES
) -> dict[str, MarketDataSource]:
    cache = HTTPCache(settings.marketdata.cache_path)
    builders = {"polymarket": PolymarketSource, "kalshi": KalshiSource}
    return {name: builders[name](cache=cache) for name in names}


SOURCE_FACTORY: Callable[[Settings, tuple[str, ...]], dict[str, MarketDataSource]] = make_sources
XVENUE_FACTORY: Callable[[], CrossVenueFetcher] = CrossVenueFetcher


async def close_all(sources: dict[str, MarketDataSource]) -> None:
    for src in sources.values():
        await src.aclose()


def open_store(db: Path, settings: Settings) -> Store:
    return Store(db, max_quote_staleness_hours=settings.marketdata.max_quote_staleness_hours)


def confirm(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def format_snapshot(snap: SnapshotResult) -> str:
    lines = []
    for q in snap.quotes:
        p = "n/a" if q.probability is None else f"{q.probability:.3f}"
        depth = (
            f"liquidity ${q.liquidity_usd:,.0f}"
            if q.liquidity_usd is not None
            else f"open interest {q.open_interest:,.0f}"
            if q.open_interest is not None
            else "depth unknown"
        )
        lines.append(f"  {q.source:<11} {q.market_id[:40]:<40} {p}  ({depth})")
    lines += [f"  error: {e}" for e in snap.errors]
    return "\n".join(lines) or "  no linked markets"


# --------------------------------------------------------------------------- link-search


def cmd_link_search(args) -> int:
    settings = load_config(args.config_dir).settings
    store = open_store(args.db, settings)
    question = None
    if args.question:
        question = store.get_question(args.question)
        if question is None:
            raise StoreError(f"unknown question {args.question!r}; run it once or upsert it first")
    names = VENUES if args.source == "both" else (args.source,)
    sources = SOURCE_FACTORY(settings, names)

    async def go():
        try:
            return await search_venues(list(sources.values()), args.query, args.limit)
        finally:
            await close_all(sources)

    results = asyncio.run(go())
    print(format_candidates(results, question))
    if question is None or not results.markets:
        if question is None and results.markets:
            print("Pass --question <id> to review criteria side by side and confirm links.")
        return 0

    picks = input("Link which candidates? Numbers separated by commas, blank for none: ")
    chosen = [int(x) for x in picks.replace(" ", "").split(",") if x.isdigit()]
    saved = 0
    for i in chosen:
        if not 1 <= i <= len(results.markets):
            print(f"  #{i}: no such candidate")
            continue
        m = results.markets[i - 1]
        if confirm(
            f"  #{i} {m.source}:{m.id}: do both questions resolve on the same event under the "
            "same criteria? [y/N] "
        ):
            store.save_external_market(m)
            store.add_external_ref(question.id, ExternalRef(source=m.source, market_id=m.id))
            saved += 1
            print(f"  linked {m.source}:{m.id}")
        else:
            print(f"  skipped {m.source}:{m.id}")
    print(f"{saved} link(s) saved for {question.id}.")
    return 0


# --------------------------------------------------------------------------- link-add


def cmd_link_add(args) -> int:
    settings = load_config(args.config_dir).settings
    store = open_store(args.db, settings)
    question = store.get_question(args.question_id)
    if question is None:
        raise StoreError(f"unknown question {args.question_id!r}")
    sources = SOURCE_FACTORY(settings, (args.source,))

    async def go():
        try:
            return await sources[args.source].get_market(args.market_id)
        finally:
            await close_all(sources)

    m = asyncio.run(go())
    print(describe(m))
    print(
        side_by_side(
            f"OUR QUESTION ({question.id})",
            question.resolution_criteria,
            f"{m.source.upper()} {m.id}",
            m.resolution_criteria,
        )
    )
    if not args.yes and not confirm("Save this link? [y/N] "):
        print("Not linked.")
        return 0
    store.save_external_market(m)
    added = store.add_external_ref(
        question.id, ExternalRef(source=m.source, market_id=m.id, note=args.note)
    )
    print("Linked." if added else "Already linked.")
    return 0


# --------------------------------------------------------------------------- snapshot


def cmd_snapshot(args) -> int:
    settings = load_config(args.config_dir).settings
    store = open_store(args.db, settings)
    ids = [args.question] if args.question else store.linked_question_ids()
    if not ids:
        print("No unresolved questions with linked markets.")
        return 0
    sources = SOURCE_FACTORY(settings, VENUES)

    async def go():
        try:
            return [await snapshot_question(store, sources, qid) for qid in ids]
        finally:
            await close_all(sources)

    failed = 0
    for snap in asyncio.run(go()):
        print(f"{snap.question_id}:")
        print(format_snapshot(snap))
        failed += bool(snap.errors)
    return 0 if not failed else 4


# --------------------------------------------------------------------------- compare


def cmd_compare(args) -> int:
    settings = load_config(args.config_dir).settings
    store = open_store(args.db, settings)
    if store.get_question(args.question_id) is None:
        raise StoreError(f"unknown question {args.question_id!r}")
    comparisons = build_comparisons(store, args.question_id, settings.marketdata)
    if not comparisons:
        print(f"{args.question_id} has no runs yet.")
    for c in comparisons:
        print(format_comparison(c))
        print()
    return 0


# --------------------------------------------------------------------------- xvenue


def cmd_xvenue(args) -> int:
    settings = load_config(args.config_dir).settings
    pairs = load_pairs(args.pairs)
    fetcher = XVENUE_FACTORY()

    async def go():
        try:
            return await compare_all(
                fetcher, pairs, only=set(args.only or []) or None, use_clob=not args.gamma_only
            )
        finally:
            await fetcher.aclose()

    report = asyncio.run(go())
    print(format_report(report, show_all=args.all))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report_json(report), indent=1))
        print(f"\nwrote {args.json}")
    if not args.no_save:
        quotes = report_quotes(report)
        if quotes:
            open_store(args.db, settings).save_quotes(quotes, phase="xvenue")
            print(f"stored {len(quotes)} quotes (phase xvenue) in {args.db}")
    return 0 if not any(e.error for e in report.events) else 4


# --------------------------------------------------------------------------- import-markets


def cmd_import_markets(args) -> int:
    config = load_config(args.config_dir)
    names = VENUES if args.source == "both" else (args.source,)
    sources = SOURCE_FACTORY(config.settings, names)

    async def go():
        try:
            return await import_markets(
                list(sources.values()),
                config.models,
                args.out,
                today=date.today(),
                limit_per_source=args.limit,
                min_days=args.min_days,
                max_pages=args.pages,
            )
        finally:
            await close_all(sources)

    report = asyncio.run(go())
    for path in report.written:
        print(f"wrote {path}")
    print(
        f"{len(report.written)} written, {report.existing} already existed, "
        f"{report.too_soon} closing too soon, {report.contaminated} skipped by leakage rule, "
        f"{report.partially_contaminated} with some models excluded"
    )
    for reason, n in sorted(report.skipped_non_binary.items()):
        print(f"skipped (not binary) {reason}: {n}")
    for name, err in report.errors.items():
        print(f"{name}: failed ({err})")
    return 0

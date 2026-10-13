"""link-search, link-add, snapshot, compare, import-markets, market-informed runs and external
scoring through the CLI, with both venues served from recorded fixtures (no network)."""

import builtins
from datetime import date

import pytest

from consensus_engine import cli_marketdata as md
from consensus_engine.cli import EXIT_OK, EXIT_USAGE, main
from consensus_engine.config import MarketDataSettings, load_config
from consensus_engine.marketdata.compare import depth_class, divergence_flag
from consensus_engine.marketdata.http import ReadOnlyHTTP
from consensus_engine.marketdata.importer import import_markets
from consensus_engine.marketdata.kalshi import BASE_URL, KalshiSource
from consensus_engine.marketdata.linking import side_by_side
from consensus_engine.marketdata.models import ExternalQuote
from consensus_engine.marketdata.polymarket import CLOB_URL, GAMMA_URL, PolymarketSource
from consensus_engine.store import Store

from .marketdata_helpers import FixtureTransport, load, no_sleep

KP = "/trade-api/v2"
K_MARKET = load("kalshi/market.json")["market"]
K_TICKER, K_EVENT = K_MARKET["ticker"], K_MARKET["event_ticker"]
P_ID = load("polymarket/market.json")["id"]
QUESTION_YAML = """\
id: md-test
text: Will Palantir mention revenue guidance on its next earnings call?
resolution_criteria: Resolves YES if the phrase is said on the call.
resolves_at: 2026-11-16
"""


def fixture_sources(settings, names=md.VENUES):
    kalshi = FixtureTransport(
        {
            f"{KP}/series": "kalshi/series.json",
            (
                f"{KP}/events",
                frozenset({("series_ticker", "KXEARNINGSMENTIONPLTR")}),
            ): "kalshi/events_series_pltr_mention.json",
            f"{KP}/events": "kalshi/events_open_page2.json",
            f"{KP}/markets/{K_TICKER}": "kalshi/market.json",
            f"{KP}/events/{K_EVENT}": "kalshi/event.json",
        }
    )
    gamma = FixtureTransport(
        {
            "/public-search": "polymarket/public_search.json",
            f"/markets/{P_ID}": "polymarket/market.json",
            "/markets": "polymarket/markets_open_page.json",
        }
    )
    clob = FixtureTransport(
        {"/book": "polymarket/book.json", "/midpoint": "polymarket/midpoint.json"}
    )
    built = {
        "kalshi": KalshiSource(ReadOnlyHTTP(BASE_URL, transport=kalshi, sleep=no_sleep)),
        "polymarket": PolymarketSource(
            ReadOnlyHTTP(GAMMA_URL, transport=gamma, sleep=no_sleep),
            ReadOnlyHTTP(CLOB_URL, transport=clob, sleep=no_sleep),
        ),
    }
    return {n: built[n] for n in names}


@pytest.fixture
def env(tmp_path, monkeypatch, config_dir):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(md, "SOURCE_FACTORY", fixture_sources)
    q = tmp_path / "q.yaml"
    q.write_text(QUESTION_YAML)
    db = tmp_path / "md.sqlite"
    common = ["--db", str(db), "--config-dir", str(config_dir)]
    return q, db, common


def answers(monkeypatch, *replies):
    it = iter(replies)
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(it))


def run_once(q, common, *extra):
    return main(["run-question", str(q), "--rounds", "1", *common, *extra])


def test_link_search_lists_both_venues(env, capsys):
    _, _, common = env
    assert main(["link-search", "palantir earnings", *common]) == EXIT_OK
    out = capsys.readouterr().out
    assert "[kalshi]" in out and "[polymarket]" in out
    assert "--question" in out  # hint to confirm links


def test_link_search_saves_only_confirmed(env, capsys, monkeypatch):
    q, db, common = env
    run_once(q, common)
    answers(monkeypatch, "1,2,99", "y", "n")
    assert main(["link-search", "palantir earnings", "--question", "md-test", *common]) == EXIT_OK
    out = capsys.readouterr().out
    assert "OUR QUESTION (md-test" in out and " | " in out  # side-by-side criteria
    assert "1 link(s) saved" in out and "#99: no such candidate" in out
    assert len(Store(db).external_refs("md-test")) == 1


def test_link_add_requires_confirmation(env, capsys, monkeypatch):
    q, db, common = env
    run_once(q, common)
    answers(monkeypatch, "n")
    assert main(["link-add", "md-test", "kalshi", K_TICKER, *common]) == EXIT_OK
    assert "Not linked." in capsys.readouterr().out
    assert main(["link-add", "md-test", "kalshi", K_TICKER, "--yes", *common]) == EXIT_OK
    assert Store(db).external_refs("md-test")[0].market_id == K_TICKER


def link_both(common):
    for src, mid in (("kalshi", K_TICKER), ("polymarket", P_ID)):
        assert main(["link-add", "md-test", src, mid, "--yes", *common]) == EXIT_OK


def test_run_snapshots_compare_and_resolve(env, capsys):
    q, db, common = env
    run_once(q, common)
    link_both(common)
    capsys.readouterr()

    assert run_once(q, common, "--rerun") == EXIT_OK
    out = capsys.readouterr().out
    assert "External quotes at run start:" in out and "External quotes at run end:" in out
    store = Store(db)
    assert len(store.quotes("kalshi", K_TICKER)) == 2

    assert main(["snapshot", *common]) == EXIT_OK
    assert len(store.quotes("kalshi", K_TICKER)) == 3

    assert main(["compare", "md-test", *common]) == EXIT_OK
    out = capsys.readouterr().out
    assert "[independent]" in out
    assert "possible edge" in out  # Kalshi: open interest ~5.4k contracts, thin
    assert "engine likely wrong" in out  # Polymarket: liquidity ~$153k, deep
    assert "Polymarket minus Kalshi" in out

    assert main(["resolve", "md-test", "yes", *common]) == EXIT_OK
    out = capsys.readouterr().out
    assert "External markets" in out
    assert "kalshi" in out.split("External markets")[1]


def test_market_informed_requires_links_and_is_tagged(env, capsys):
    q, db, common = env
    assert run_once(q, common, "--market-informed") == EXIT_USAGE
    assert "needs at least one linked market" in capsys.readouterr().err
    link_both(common)
    assert run_once(q, common, "--market-informed") == EXIT_OK
    assert "mode: market_informed" in capsys.readouterr().out
    assert Store(db).runs_for_question("md-test")[-1].mode == "market_informed"


def test_import_markets_cli(env, capsys, tmp_path):
    _, _, common = env
    out_dir = tmp_path / "cands"
    args = ["import-markets", "--out", str(out_dir), "--config-dir", common[-1], "--pages", "1"]
    assert main(args) == EXIT_OK
    out = capsys.readouterr().out
    assert "written" in out
    written = list(out_dir.glob("*.yaml"))
    assert written
    from consensus_engine.models import Question

    q = Question.from_yaml(written[0])  # every candidate is a valid question with its own link
    assert q.external_refs and q.external_refs[0].market_id in q.context


def test_importer_leakage_rule(tmp_path, config_dir):
    import asyncio

    models = load_config(config_dir).models
    future = [m.model_copy(update={"knowledge_cutoff": date(2200, 1, 1)}) for m in models]
    sources = list(fixture_sources(None).values())
    rep = asyncio.run(
        import_markets(sources, future, tmp_path, today=date(2026, 10, 14), max_pages=1)
    )
    assert not rep.written and rep.contaminated > 0  # every model "knows" the outcome

    mixed = [models[0], future[1]]
    sources = list(fixture_sources(None).values())
    rep = asyncio.run(
        import_markets(sources, mixed, tmp_path, today=date(2026, 10, 14), max_pages=1)
    )
    assert rep.written and rep.partially_contaminated == len(rep.written)
    assert "will be\n# excluded" in rep.written[0].read_text()


def test_depth_and_flags():
    s = MarketDataSettings()

    def q(**kw):
        return ExternalQuote(source="kalshi", market_id="x", timestamp="2026-10-14T00:00:00Z", **kw)

    assert depth_class(q(liquidity_usd=60_000), s) == "deep"
    assert depth_class(q(open_interest=10), s) == "thin"
    assert depth_class(q(), s) == "unknown"
    assert divergence_flag(0.05, "thin", s) is None
    assert divergence_flag(-0.2, "thin", s).startswith("possible edge")
    assert divergence_flag(0.2, "deep", s).startswith("engine likely wrong")


def test_side_by_side_columns():
    text = side_by_side("A", "left words " * 20, "B", "right")
    lines = text.splitlines()
    assert all(" | " in line for line in lines)
    assert lines[0].startswith("A") and lines[0].endswith("| B")

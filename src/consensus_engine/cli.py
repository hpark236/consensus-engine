"""Command line interface.

consensus-engine run-question questions/example.yaml [--provider mock|openrouter]
consensus-engine resolve <question_id> yes|no [--note TEXT]
consensus-engine link-search "<query>" [--question ID]   # read-only market data commands:
consensus-engine link-add <question_id> polymarket|kalshi <market_id>
consensus-engine snapshot [--question ID]
consensus-engine compare <question_id>
consensus-engine xvenue [--only ID|GROUP]
consensus-engine import-markets [--source both]
consensus-engine export-ui [--db PATH] [--out web/public/data/engine.json]
consensus-engine serve [--host 127.0.0.1] [--port 8000]       # engine server for the web UI
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import textwrap
from pathlib import Path

from consensus_engine import cli_marketdata as md
from consensus_engine.config import load_config, load_dotenv
from consensus_engine.llm import MockProvider, Provider
from consensus_engine.llm.cache import CachedProvider, ResponseCache
from consensus_engine.marketdata.http import MarketDataError
from consensus_engine.models import Question, Resolution
from consensus_engine.runner import RunOutcome, RunOverrides, execute_run, prepare_run
from consensus_engine.simulation import SimulationResult
from consensus_engine.store import ResolutionReport, StoreError

DEFAULT_DB = Path("data/consensus.sqlite")
# Mock runs default to their own database so fake forecasts never touch real bankrolls,
# reputations or track record.
MOCK_DB = Path("data/mock.sqlite")
DEFAULT_CACHE = Path("data/llm_cache.sqlite")

EXIT_OK, EXIT_USAGE, EXIT_ABORTED = 0, 2, 3


class CLIError(Exception):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="consensus-engine",
        description="Synthetic prediction market forecasting engine (simulated credits only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run-question", help="simulate one question from a YAML file")
    run.add_argument("question", type=Path, help="path to the question YAML")
    run.add_argument("--provider", choices=["mock", "openrouter"], default="mock")
    run.add_argument("--config-dir", type=Path, default=Path("config"))
    run.add_argument(
        "--db", type=Path, help=f"default: {DEFAULT_DB} (openrouter) or {MOCK_DB} (mock)"
    )
    run.add_argument("--rounds", type=int, help="override simulation.rounds")
    run.add_argument("--budget", type=float, help="override budget.max_usd_per_run (USD)")
    run.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="LLM response cache")
    run.add_argument("--no-cache", action="store_true", help="disable the LLM response cache")
    run.add_argument(
        "--rerun", action="store_true", help="allow another run of a question that has one"
    )
    run.add_argument(
        "--market-informed",
        action="store_true",
        help="show linked Polymarket/Kalshi prices to agents in trading rounds (scored separately)",
    )

    res = sub.add_parser("resolve", help="record an outcome and settle bankrolls/reputation")
    res.add_argument("question_id")
    res.add_argument("outcome", choices=["yes", "no"])
    res.add_argument("--note", default="")
    _common(res)

    ls = sub.add_parser("link-search", help="search both venues; confirm links one by one")
    ls.add_argument("query")
    ls.add_argument("--question", help="question id to compare criteria against and link to")
    ls.add_argument("--source", choices=["both", *md.VENUES], default="both")
    ls.add_argument("--limit", type=int, default=8, help="candidates per venue")
    _common(ls)

    la = sub.add_parser("link-add", help="link one known market after reviewing its criteria")
    la.add_argument("question_id")
    la.add_argument("source", choices=md.VENUES)
    la.add_argument("market_id")
    la.add_argument("--note", default="")
    la.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    _common(la)

    sn = sub.add_parser("snapshot", help="store a quote for every linked market (cron-friendly)")
    sn.add_argument("--question", help="only this question (default: all unresolved linked)")
    _common(sn)

    cp = sub.add_parser("compare", help="engine vs blind vs Polymarket vs Kalshi for a question")
    cp.add_argument("question_id")
    _common(cp)

    xv = sub.add_parser("xvenue", help="live Polymarket vs Kalshi prices on events both list")
    xv.add_argument("--pairs", type=Path, default=Path("config/crossvenue.yaml"))
    xv.add_argument("--only", action="append", help="pair id or group (repeatable)")
    xv.add_argument("--all", action="store_true", help="also show outcomes priced under 2%%")
    xv.add_argument("--json", type=Path, help="also write the full report as JSON")
    xv.add_argument("--no-save", action="store_true", help="do not store the observed quotes")
    xv.add_argument(
        "--gamma-only", action="store_true", help="skip the CLOB book refresh (faster, may lag)"
    )
    _common(xv)

    im = sub.add_parser("import-markets", help="write open binary markets as candidate questions")
    im.add_argument("--source", choices=["both", *md.VENUES], default="both")
    im.add_argument("--limit", type=int, default=25, help="max candidates per venue")
    im.add_argument("--min-days", type=int, default=2, help="skip markets closing sooner")
    im.add_argument("--pages", type=int, default=2, help="listing pages to scan per venue")
    im.add_argument("--out", type=Path, default=Path("questions/candidates"))
    im.add_argument("--config-dir", type=Path, default=Path("config"))

    ex = sub.add_parser("export-ui", help="write a JSON snapshot of the store for the web UI")
    ex.add_argument("--db", type=Path, help=f"default: {DEFAULT_DB} if it has runs, else {MOCK_DB}")
    ex.add_argument("--out", type=Path, default=Path("web/public/data/engine.json"))
    ex.add_argument("--config-dir", type=Path, default=Path("config"))

    sv = sub.add_parser("serve", help="run the engine server behind the web terminal")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    sv.add_argument("--db", type=Path, default=Path(os.environ.get("ENGINE_DB", DEFAULT_DB)))
    sv.add_argument("--config-dir", type=Path, default=Path("config"))
    sv.add_argument("--questions-dir", type=Path, default=Path("questions"))
    sv.add_argument(
        "--static", type=Path, default=Path("web/dist"), help="built web UI to serve, if present"
    )
    sv.add_argument(
        "--insecure-no-password",
        action="store_true",
        help="allow a non-local --host without ENGINE_PASSWORD (not recommended)",
    )
    return parser


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"default: {DEFAULT_DB}")
    p.add_argument("--config-dir", type=Path, default=Path("config"))


COMMANDS = {
    "link-search": md.cmd_link_search,
    "link-add": md.cmd_link_add,
    "snapshot": md.cmd_snapshot,
    "compare": md.cmd_compare,
    "xvenue": md.cmd_xvenue,
    "import-markets": md.cmd_import_markets,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run-question":
            return cmd_run_question(args)
        if args.command == "resolve":
            return cmd_resolve(args)
        if args.command == "export-ui":
            return cmd_export_ui(args)
        if args.command == "serve":
            return cmd_serve(args)
        return COMMANDS[args.command](args)
    except (CLIError, StoreError, ValueError, MarketDataError) as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_USAGE


# --------------------------------------------------------------------------- run-question


def make_provider(args, concurrency: int) -> Provider:
    if args.provider == "mock":
        return MockProvider()
    from consensus_engine.llm.openrouter import OpenRouterProvider

    load_dotenv()
    provider: Provider = OpenRouterProvider.from_env(concurrency=concurrency)
    if not args.no_cache:
        provider = CachedProvider(provider, ResponseCache(args.cache))
    return provider


def cmd_run_question(args) -> int:
    config = load_config(args.config_dir)
    if not args.question.exists():
        raise CLIError(f"question file not found: {args.question}")
    question = Question.from_yaml(args.question)
    if args.db is None:
        args.db = MOCK_DB if args.provider == "mock" else DEFAULT_DB
    store = md.open_store(args.db, config.settings)
    overrides = RunOverrides(
        rounds=args.rounds,
        budget_usd=args.budget,
        market_informed=True if args.market_informed else None,
    )
    prepared = prepare_run(store, config, question, overrides, rerun=args.rerun)
    settings = prepared.settings
    provider = make_provider(args, settings.simulation.concurrency)
    sources = md.SOURCE_FACTORY(settings, md.VENUES) if prepared.snapshotting else {}

    async def go() -> RunOutcome:
        try:
            return await execute_run(store, prepared, provider, sources)
        finally:
            await provider.aclose()
            await md.close_all(sources)

    outcome = asyncio.run(go())
    result = outcome.result
    print(format_run(result, provider.name, args.db))
    for label, snap in outcome.snapshots:
        print(f"\nExternal quotes at {label}:")
        print(md.format_snapshot(snap))
    return EXIT_OK if result.status == "completed" else EXIT_ABORTED


def _fmt(p: float | None) -> str:
    return "  n/a" if p is None else f"{p:.3f}"


def format_run(r: SimulationResult, provider: str, db: Path) -> str:
    rounds = max((f.round for f in r.forecasts), default=0)
    b = r.budget
    if provider == "mock":
        cost = (
            f"$0.00 spent (mock). Budget meter: ${b.spent_usd:.4f} at configured prices,"
            " from rough mock token counts"
        )
    else:
        cost = f"${b.spent_usd:.4f} estimated from token counts"
    lines = [
        f"Run {r.run_id}  [{provider}]  mode: {r.mode}  status: {r.status}",
        f"Question: {r.question.text}",
        f"Resolves: {r.question.resolves_at}   id: {r.question.id}",
        f"Agents: {len(r.participants)} active, {len(r.excluded_agents)} excluded by leakage rule"
        f"   Rounds: blind + {rounds} trading",
        "",
        f"  Final market price (YES)     {_fmt(r.final_price)}",
        f"  Reputation-weighted belief   {_fmt(r.reputation_weighted_average)}",
        f"  Blind round-0 average        {_fmt(r.blind_average)}",
        "",
        f"Trades: {len(r.trades)}   Price path: {_path(r.price_path)}",
        f"LLM calls: {b.calls} ({b.cached_calls} cached)   Tokens: {b.input_tokens} in /"
        f" {b.output_tokens} out   Cost: {cost}",
    ]
    if r.error:
        lines.append(f"ABORTED: {r.error}")
    if r.excluded_agents:
        lines.append("Excluded (cutoff after resolves_at): " + ", ".join(r.excluded_agents))
    if r.failures:
        lines.append(f"Failed calls: {len(r.failures)}")
        lines += [f"  round {f.round} {f.agent_id}: {f.error[:120]}" for f in r.failures[:10]]

    blind = {f.agent_id: f.p for f in r.forecasts if f.round == 0}
    n_trades = {aid: 0 for aid in r.participants}
    for t in r.trades:
        n_trades[t.agent_id] += 1
    lines += ["", f"{'agent':44} {'blind':>6} {'final':>6} {'trades':>6} {'credits Δ':>10}"]
    for aid in sorted(r.participants):
        final = r.final_beliefs.get(aid)
        delta = r.bankrolls_end[aid] - r.bankrolls_start[aid]
        lines.append(
            f"{aid[:44]:44} {_fmt(blind.get(aid)):>6} {_fmt(final.p if final else None):>6}"
            f" {n_trades[aid]:>6} {delta:>10.1f}"
        )
    lines += ["", "Final rationales:"]
    for aid in sorted(r.final_beliefs):
        f = r.final_beliefs[aid]
        body = textwrap.shorten(f.rationale, width=160, placeholder="...")
        lines.append(f"  {aid} (p={f.p:.2f}, {f.confidence}): {body}")
    lines += ["", f"Saved to {db}"]
    return "\n".join(lines)


def _path(path: list[float], keep: int = 8) -> str:
    shown = path if len(path) <= keep else [*path[:1], *path[-(keep - 1) :]]
    text = " -> ".join(f"{p:.3f}" for p in shown)
    return text if len(path) <= keep else text.replace(" -> ", " -> ... -> ", 1)


# --------------------------------------------------------------------------- export-ui


def cmd_export_ui(args) -> int:
    from consensus_engine.ui_export import build_export, write_export

    config = load_config(args.config_dir)
    db = args.db
    if db is None:
        db = DEFAULT_DB if DEFAULT_DB.exists() and _has_runs(DEFAULT_DB) else MOCK_DB
    if not Path(db).exists():
        raise CLIError(f"database not found: {db}")
    store = md.open_store(db, config.settings)
    data = build_export(store, config, str(db))
    write_export(data, args.out)
    print(
        f"Wrote {args.out} from {db}: {len(data['questions'])} questions, {len(data['runs'])} runs,"
        f" provenance {data['provenance']}"
    )
    return EXIT_OK


def _has_runs(db: Path) -> bool:
    from sqlmodel import select

    from consensus_engine.store import RunRow, Store

    with Store(db).session() as s:
        return s.exec(select(RunRow).limit(1)).first() is not None


# --------------------------------------------------------------------------- serve

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Local dev servers plus the deployed engine UI; add more with ENGINE_CORS_ORIGINS.
DEV_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://consensus-engine-rose.vercel.app",
)


def cmd_serve(args) -> int:
    import uvicorn

    from consensus_engine.server import create_app

    load_dotenv()
    password = os.environ.get("ENGINE_PASSWORD") or None
    if args.host not in LOCAL_HOSTS and not password and not args.insecure_no_password:
        raise CLIError(
            f"refusing to listen on {args.host} without ENGINE_PASSWORD: anyone who can reach "
            "it could launch runs on your OpenRouter key"
        )
    if args.db.resolve() == MOCK_DB.resolve():
        raise CLIError("the engine server serves live data only; mock.sqlite is for the CLI")
    extra = os.environ.get("ENGINE_CORS_ORIGINS", "")
    origins = DEV_ORIGINS + tuple(o.strip() for o in extra.split(",") if o.strip())
    try:
        app = create_app(
            db_path=args.db,
            config_dir=args.config_dir,
            questions_dir=args.questions_dir,
            password=password,
            cors_origins=origins,
            static_dir=args.static,
            snapshot_hours=float(os.environ.get("ENGINE_SNAPSHOT_HOURS", "0")),
            warm_xvenue=True,
            daily_budget_usd=float(os.environ.get("ENGINE_DAILY_BUDGET_USD", "10")),
        )
    except RuntimeError as e:
        raise CLIError(str(e)) from e
    where = f"http://{args.host}:{args.port}"
    print(f"consensus-engine server on {where}  db={args.db}  auth={'on' if password else 'off'}")
    if (args.static / "index.html").exists():
        print(f"Web UI: {where}/")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return EXIT_OK


# --------------------------------------------------------------------------- resolve


def cmd_resolve(args) -> int:
    store = md.open_store(args.db, load_config(args.config_dir).settings)
    report = store.resolve(
        Resolution(question_id=args.question_id, outcome=args.outcome == "yes", note=args.note)
    )
    print(format_resolution(report))
    n, _ = store.engine_calibration("market")
    print(f"\nResolved questions scored so far (market price): {n}")
    return EXIT_OK


def format_resolution(rep: ResolutionReport) -> str:
    lines = [
        f"Resolved {rep.question_id}: {'YES' if rep.outcome else 'NO'}",
        "",
        f"{'run':34} {'source':20} {'p':>6} {'brier':>7} {'logloss':>8}",
    ]
    for s in rep.run_scores:
        lines.append(
            f"{s.run_id[:34]:34} {s.source:20} {s.p:>6.3f} {s.brier:>7.4f} {s.log_loss:>8.4f}"
        )
    lines += [
        "",
        f"{'agent':44} {'p':>6} {'brier':>7} {'logloss':>8} {'payout':>9} {'bankroll':>9}"
        f" {'rep':>6}",
    ]
    for a in rep.agents:
        flag = "  [leakage: not counted in reputation]" if a.leakage_flag else ""
        lines.append(
            f"{a.agent_id[:44]:44} {a.p:>6.3f} {a.brier:>7.4f} {a.log_loss:>8.4f}"
            f" {a.payout:>9.1f} {a.bankroll_after:>9.1f} {a.reputation_after:>6.3f}{flag}"
        )
    if rep.external_scores or rep.external_skipped:
        lines += ["", "External markets (quote closest to each run's forecast time):"]
        for e in rep.external_scores:
            lines.append(
                f"  {e.source:<11} {e.market_id[:30]:<30} [{e.mode}] p={e.p:.3f}"
                f" brier={e.brier:.4f} logloss={e.log_loss:.4f}"
            )
        lines += [f"  not scored: {s}" for s in rep.external_skipped]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())

"""Command line interface.

consensus-engine run-question questions/example.yaml [--provider mock|openrouter]
consensus-engine resolve <question_id> yes|no [--note TEXT]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import textwrap
from pathlib import Path

from consensus_engine.config import load_config, load_dotenv
from consensus_engine.llm import MockProvider, Provider
from consensus_engine.llm.cache import CachedProvider, ResponseCache
from consensus_engine.models import Question, Resolution
from consensus_engine.simulation import SimulationResult, build_agent_specs, run_simulation
from consensus_engine.store import ResolutionReport, Store, StoreError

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

    res = sub.add_parser("resolve", help="record an outcome and settle bankrolls/reputation")
    res.add_argument("question_id")
    res.add_argument("outcome", choices=["yes", "no"])
    res.add_argument("--note", default="")
    res.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"default: {DEFAULT_DB}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run-question":
            return cmd_run_question(args)
        return cmd_resolve(args)
    except (CLIError, StoreError, ValueError) as e:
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
    settings = config.settings
    if args.rounds is not None:
        settings.simulation.rounds = args.rounds
    if args.budget is not None:
        settings.budget.max_usd_per_run = args.budget

    if not args.question.exists():
        raise CLIError(f"question file not found: {args.question}")
    question = Question.from_yaml(args.question)
    if args.db is None:
        args.db = MOCK_DB if args.provider == "mock" else DEFAULT_DB
    store = Store(args.db)
    store.upsert_question(question)
    if store.get_resolution(question.id) is not None:
        raise CLIError(f"question {question.id!r} is already resolved; nothing to forecast")
    if store.runs_for_question(question.id) and not args.rerun:
        raise CLIError(
            f"question {question.id!r} already has a run. Each run is its own market and its "
            "positions settle into the same bankrolls, so reruns are opt-in: pass --rerun"
        )

    agents = store.ensure_agents(config)
    specs = build_agent_specs(config, agents)
    provider = make_provider(args, settings.simulation.concurrency)

    async def go() -> SimulationResult:
        try:
            return await run_simulation(question, specs, provider, settings)
        finally:
            await provider.aclose()

    result = asyncio.run(go())
    store.save_run(result, provider.name, settings.model_dump_json())
    print(format_run(result, provider.name, args.db))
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
        f"Run {r.run_id}  [{provider}]  status: {r.status}",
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


# --------------------------------------------------------------------------- resolve


def cmd_resolve(args) -> int:
    store = Store(args.db)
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
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())

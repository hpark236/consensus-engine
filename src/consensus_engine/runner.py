"""One simulation run end to end: checks, external snapshots, simulate, persist.

Shared by the CLI (`run-question`) and the engine server so both enforce the same rules:
resolved questions cannot be forecast, reruns are opt-in, market-informed mode needs a
linked market, and every run is saved with its provider name.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from consensus_engine.config import EngineConfig, Settings
from consensus_engine.llm import Provider
from consensus_engine.marketdata.base import MarketDataSource
from consensus_engine.marketdata.snapshot import (
    SnapshotResult,
    as_external_prices,
    snapshot_question,
)
from consensus_engine.models import Agent, Question
from consensus_engine.simulation import (
    AgentSpec,
    EventSink,
    SimulationResult,
    build_agent_specs,
    run_simulation,
)
from consensus_engine.store import Store


class RunRejected(ValueError):
    """The run request breaks a rule; nothing was spent or saved."""


@dataclass
class RunOverrides:
    rounds: int | None = None
    budget_usd: float | None = None
    liquidity_b: float | None = None
    kelly_fraction: float | None = None
    market_informed: bool | None = None
    agent_ids: list[str] | None = None  # subset of the roster; None = whole roster


@dataclass
class PreparedRun:
    question: Question
    settings: Settings
    specs: list[AgentSpec]
    snapshotting: bool
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass
class RunOutcome:
    result: SimulationResult
    snapshots: list[tuple[str, SnapshotResult]]


def apply_overrides(settings: Settings, o: RunOverrides) -> Settings:
    s = settings.model_copy(deep=True)
    if o.rounds is not None:
        if not 1 <= o.rounds <= 10:
            raise RunRejected("rounds must be between 1 and 10")
        s.simulation.rounds = o.rounds
    if o.budget_usd is not None:
        if not 0 < o.budget_usd <= 50:
            raise RunRejected("budget must be above $0 and at most $50 per run")
        s.budget.max_usd_per_run = o.budget_usd
    if o.liquidity_b is not None:
        if o.liquidity_b <= 0:
            raise RunRejected("liquidity b must be positive")
        s.market.liquidity_b = o.liquidity_b
    if o.kelly_fraction is not None:
        if not 0 < o.kelly_fraction <= 1:
            raise RunRejected("Kelly fraction must be in (0, 1]")
        s.market.kelly_fraction = o.kelly_fraction
    if o.market_informed is not None:
        s.simulation.market_informed = o.market_informed
    return s


def prepare_run(
    store: Store,
    config: EngineConfig,
    question: Question,
    overrides: RunOverrides | None = None,
    *,
    rerun: bool = False,
) -> PreparedRun:
    o = overrides or RunOverrides()
    settings = apply_overrides(config.settings, o)
    store.upsert_question(question)
    if store.get_resolution(question.id) is not None:
        raise RunRejected(f"question {question.id!r} is already resolved; nothing to forecast")
    if store.runs_for_question(question.id) and not rerun:
        raise RunRejected(
            f"question {question.id!r} already has a run. Each run is its own market and its "
            "positions settle into the same bankrolls, so reruns are opt-in (--rerun)"
        )
    refs = store.external_refs(question.id)
    informed = settings.simulation.market_informed
    if informed and not refs:
        raise RunRejected("market-informed mode needs at least one linked market (link-search)")

    agents: dict[str, Agent] = store.ensure_agents(config)
    specs = build_agent_specs(config, agents)
    if o.agent_ids is not None:
        wanted = set(o.agent_ids)
        unknown = wanted - {s.agent.id for s in specs}
        if unknown:
            raise RunRejected(f"unknown agents: {', '.join(sorted(unknown))}")
        specs = [s for s in specs if s.agent.id in wanted]
        if not specs:
            raise RunRejected("select at least one agent")
    return PreparedRun(
        question=question,
        settings=settings,
        specs=specs,
        snapshotting=bool(refs) and (settings.marketdata.snapshot_on_run or informed),
    )


async def execute_run(
    store: Store,
    prepared: PreparedRun,
    provider: Provider,
    sources: dict[str, MarketDataSource],
    *,
    on_event: EventSink | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> RunOutcome:
    """Snapshot linked markets, simulate, snapshot again, then save the run.

    The caller owns `provider` and `sources` (and closes them).
    """
    q, settings, run_id = prepared.question, prepared.settings, prepared.run_id
    snaps: list[tuple[str, SnapshotResult]] = []

    async def snap(phase: str, label: str) -> SnapshotResult:
        result = await snapshot_question(store, sources, q.id, run_id=run_id, phase=phase)
        snaps.append((label, result))
        if on_event is not None:
            on_event(
                {
                    "type": "snapshot",
                    "run_id": run_id,
                    "phase": phase,
                    "quotes": [
                        {
                            "source": x.source,
                            "market_id": x.market_id,
                            "probability": x.probability,
                            "liquidity_usd": x.liquidity_usd,
                            "open_interest": x.open_interest,
                            "t": x.timestamp.isoformat(),
                        }
                        for x in result.quotes
                    ],
                    "errors": result.errors,
                }
            )
        return result

    external = None
    if prepared.snapshotting:
        start = await snap("run_start", "run start")
        if settings.simulation.market_informed:
            external = as_external_prices(start.quotes)
            if not external:
                raise RunRejected("market-informed mode: no linked market returned a price")
    result = await run_simulation(
        q,
        prepared.specs,
        provider,
        settings,
        run_id=run_id,
        external_prices=external,
        on_event=on_event,
        should_stop=should_stop,
    )
    if prepared.snapshotting:
        await snap("run_end", "run end")
    store.save_run(result, provider.name, settings.model_dump_json())
    return RunOutcome(result=result, snapshots=snaps)

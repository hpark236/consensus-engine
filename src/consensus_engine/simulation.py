"""Run one question: a blind round 0, then N trading rounds against an LMSR market.

The LLM only supplies beliefs. Trades are computed by `kelly.size_trade` and executed by
`lmsr.apply_trade`, one agent at a time in a seeded order, so a run is fully auditable.
Nothing in here touches the database; `store.py` persists the returned SimulationResult.

Callers that want to watch a run live pass `on_event`: it receives plain JSON-safe dicts
(run_started, round_started, forecast, agent_failed, trade, hold, round_finished,
run_finished) as they happen. `should_stop` lets a caller abort between calls and trades;
the partial result is returned with status "aborted_user".
"""

from __future__ import annotations

import asyncio
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from consensus_engine import lmsr
from consensus_engine.config import EngineConfig, ModelConfig, Persona, Settings
from consensus_engine.kelly import size_trade
from consensus_engine.leakage import is_contaminated
from consensus_engine.llm.base import (
    BudgetExceeded,
    BudgetTracker,
    JudgmentParseError,
    Provider,
    ProviderError,
    request_judgment_detailed,
)
from consensus_engine.llm.prompts import ExternalPrice, RoundContext, build_messages
from consensus_engine.models import (
    Agent,
    Forecast,
    LLMJudgment,
    Market,
    Position,
    Question,
    Side,
    Trade,
    utcnow,
)
from consensus_engine.scoring import weighted_mean

RunStatus = Literal["completed", "aborted_budget", "aborted_user"]
EventSink = Callable[[dict[str, Any]], None]


class StopRequested(Exception):
    pass


@dataclass(frozen=True)
class AgentSpec:
    agent: Agent
    model: ModelConfig
    persona: Persona


@dataclass
class AgentFailure:
    agent_id: str
    round: int
    error: str


@dataclass
class SimulationResult:
    run_id: str
    question: Question
    status: RunStatus
    started_at: datetime
    finished_at: datetime
    market: Market
    price_path: list[float]
    forecasts: list[Forecast]
    trades: list[Trade]
    positions: dict[str, Position]
    bankrolls_start: dict[str, float]
    bankrolls_end: dict[str, float]
    participants: list[str]
    excluded_agents: list[str]
    failures: list[AgentFailure]
    budget: BudgetTracker
    error: str | None = None
    mode: Literal["independent", "market_informed"] = "independent"
    final_beliefs: dict[str, Forecast] = field(default_factory=dict)
    reputations: dict[str, float] = field(default_factory=dict)

    @property
    def final_price(self) -> float:
        return lmsr.market_price(self.market)

    @property
    def blind_average(self) -> float | None:
        blind = [f.p for f in self.forecasts if f.round == 0]
        return sum(blind) / len(blind) if blind else None

    @property
    def reputation_weighted_average(self) -> float | None:
        if not self.final_beliefs:
            return None
        ids = sorted(self.final_beliefs)
        return weighted_mean(
            [self.final_beliefs[i].p for i in ids], [self.reputations[i] for i in ids]
        )


def build_agent_specs(config: EngineConfig, agents: dict[str, Agent]) -> list[AgentSpec]:
    """Pair each roster entry with its persisted Agent (bankroll, reputation) and configs."""
    specs = []
    for entry in config.roster():
        agent = agents[Agent.make_id(entry.model, entry.persona)]
        specs.append(
            AgentSpec(
                agent=agent, model=config.model(entry.model), persona=config.persona(entry.persona)
            )
        )
    return specs


async def run_simulation(
    question: Question,
    specs: list[AgentSpec],
    provider: Provider,
    settings: Settings,
    *,
    run_id: str | None = None,
    clock: Callable[[], datetime] = utcnow,
    external_prices: list[ExternalPrice] | None = None,
    on_event: EventSink | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> SimulationResult:
    """Simulate one question.

    `external_prices` switches on market-informed mode: those public prices are shown to agents
    in trading rounds (never in the blind round) and the result is tagged so it is scored
    separately. By default agents see no external prices.
    """
    run_id = run_id or uuid.uuid4().hex
    external = tuple(external_prices or ())
    started_at = clock()
    sim = settings.simulation

    leak_policy = settings.leakage.policy
    flagged = {
        s.agent.id for s in specs if is_contaminated(question.resolves_at, s.model.knowledge_cutoff)
    }
    excluded = sorted(flagged) if leak_policy == "exclude" else []
    active = [s for s in specs if s.agent.id not in excluded]
    if not active:
        raise ValueError(
            "no eligible agents: every model's knowledge cutoff is after the question resolves"
        )

    market = Market(question_id=question.id, b=settings.market.liquidity_b)
    price_path = [lmsr.market_price(market)]
    bankrolls = {s.agent.id: s.agent.bankroll for s in active}
    bankrolls_start = dict(bankrolls)
    positions = {s.agent.id: Position(agent_id=s.agent.id) for s in active}
    forecasts: list[Forecast] = []
    trades: list[Trade] = []
    failures: list[AgentFailure] = []
    latest: dict[str, Forecast] = {}
    budget = BudgetTracker(settings.budget.max_usd_per_run)
    today = started_at.date()

    def emit(kind: str, **data: Any) -> None:
        if on_event is not None:
            on_event({"type": kind, "run_id": run_id, "t": clock().isoformat(), **data})

    def check_stop() -> None:
        if should_stop is not None and should_stop():
            raise StopRequested

    emit(
        "run_started",
        question_id=question.id,
        question_text=question.text,
        mode="market_informed" if external else "independent",
        rounds=sim.rounds,
        b=market.b,
        kelly_fraction=settings.market.kelly_fraction,
        budget_usd=budget.cap_usd,
        price=price_path[0],
        participants=[
            {
                "agent_id": s.agent.id,
                "model": s.model.id,
                "persona": s.persona.id,
                "bankroll": s.agent.bankroll,
                "reputation": s.agent.reputation,
                "leakage_flag": s.agent.id in flagged,
            }
            for s in active
        ],
        excluded=excluded,
        external=[{"source": e.source, "probability": e.probability} for e in external],
    )

    async def ask(spec: AgentSpec, ctx: RoundContext) -> tuple[AgentSpec, LLMJudgment] | None:
        if should_stop is not None and should_stop():
            return None
        messages = build_messages(question, spec.persona, ctx)
        try:
            judged = await request_judgment_detailed(
                provider,
                spec.model,
                messages,
                budget,
                max_tokens=sim.max_tokens,
                temperature=sim.temperature,
            )
        except (JudgmentParseError, ProviderError) as e:
            error = f"{type(e).__name__}: {e}"
            failures.append(AgentFailure(spec.agent.id, ctx.round, error))
            emit("agent_failed", agent_id=spec.agent.id, round=ctx.round, error=error)
            return None
        judgment = judged.judgment
        forecast = Forecast(
            run_id=run_id,
            question_id=question.id,
            agent_id=spec.agent.id,
            model=spec.model.id,
            persona=spec.persona.id,
            round=ctx.round,
            p=judgment.p,
            confidence=judgment.confidence,
            rationale=judgment.rationale,
            market_price_seen=ctx.price,
            leakage_flag=spec.agent.id in flagged,
            reasoning=judged.reasoning,
            cost_usd=judged.cost_usd,
            created_at=clock(),
        )
        forecasts.append(forecast)
        latest[spec.agent.id] = forecast
        emit(
            "forecast",
            agent_id=spec.agent.id,
            model=spec.model.id,
            persona=spec.persona.id,
            round=ctx.round,
            p=forecast.p,
            previous_p=ctx.previous_p,
            confidence=forecast.confidence,
            rationale=forecast.rationale,
            reasoning=forecast.reasoning,
            market_price_seen=ctx.price,
            cost_usd=judged.cost_usd,
            cached=judged.cached,
            attempts=judged.attempts,
            input_tokens=judged.input_tokens,
            output_tokens=judged.output_tokens,
            spent_usd=budget.spent_usd,
        )
        return spec, judgment

    async def run_round(contexts: dict[str, RoundContext]) -> list[tuple[AgentSpec, LLMJudgment]]:
        async with asyncio.TaskGroup() as tg:
            tasks = [tg.create_task(ask(s, contexts[s.agent.id])) for s in active]
        return [r for t in tasks if (r := t.result()) is not None]

    status: RunStatus = "completed"
    error: str | None = None
    try:
        # Round 0: blind, independent forecasts. No price, no bankroll, no trades.
        emit("round_started", round=0, price=None)
        await run_round({s.agent.id: RoundContext(0, sim.rounds, today) for s in active})
        check_stop()
        emit("round_finished", round=0, price=None, spent_usd=budget.spent_usd, n_trades=0)

        for rnd in range(1, sim.rounds + 1):
            check_stop()
            seen_price = lmsr.market_price(market)
            emit("round_started", round=rnd, price=seen_price)
            n_before = len(trades)
            contexts = {
                s.agent.id: RoundContext(
                    round=rnd,
                    total_rounds=sim.rounds,
                    today=today,
                    price=seen_price,
                    price_path=price_path[-sim.price_path_len :],
                    bankroll=bankrolls[s.agent.id],
                    previous_p=latest[s.agent.id].p if s.agent.id in latest else None,
                    external=external,
                )
                for s in active
            }
            results = await run_round(contexts)

            # Execute in a seeded order so no agent always trades first.
            order = sorted(results, key=lambda r: r[0].agent.id)
            random.Random(f"{question.id}:{rnd}").shuffle(order)
            for spec, judgment in order:
                check_stop()
                aid = spec.agent.id
                bankroll_before = bankrolls[aid]
                decision = size_trade(
                    judgment.p,
                    market,
                    bankroll_before,
                    settings.market.kelly_fraction,
                    settings.market.min_stake,
                )
                if decision is None:
                    emit(
                        "hold",
                        agent_id=aid,
                        round=rnd,
                        belief=judgment.p,
                        price=lmsr.market_price(market),
                        bankroll=bankroll_before,
                        reason=_hold_reason(judgment.p, lmsr.market_price(market), bankroll_before),
                    )
                    continue
                before = lmsr.market_price(market)
                market, charged = lmsr.apply_trade(market, decision.side, decision.shares)
                after = lmsr.market_price(market)
                bankrolls[aid] = max(bankrolls[aid] - charged, 0.0)
                pos = positions[aid]
                positions[aid] = pos.model_copy(
                    update={
                        "yes_shares": pos.yes_shares
                        + (decision.shares if decision.side is Side.YES else 0.0),
                        "no_shares": pos.no_shares
                        + (decision.shares if decision.side is Side.NO else 0.0),
                        "cost_paid": pos.cost_paid + charged,
                    }
                )
                trade = Trade(
                    run_id=run_id,
                    question_id=question.id,
                    agent_id=aid,
                    round=rnd,
                    side=decision.side,
                    shares=decision.shares,
                    cost=charged,
                    price_before=before,
                    price_after=after,
                    belief=judgment.p,
                    bankroll_before=bankroll_before,
                    full_kelly=decision.full_kelly,
                    stake=decision.stake,
                    capped_at_belief=decision.capped_at_belief,
                    created_at=clock(),
                )
                trades.append(trade)
                price_path.append(after)
                emit(
                    "trade",
                    **trade.model_dump(
                        mode="json", exclude={"run_id", "question_id", "created_at"}
                    ),
                    bankroll_after=bankrolls[aid],
                    kelly_fraction=settings.market.kelly_fraction,
                )
            emit(
                "round_finished",
                round=rnd,
                price=lmsr.market_price(market),
                spent_usd=budget.spent_usd,
                n_trades=len(trades) - n_before,
            )
    except* BudgetExceeded as group:
        status = "aborted_budget"
        error = str(group.exceptions[0])
    except* StopRequested:
        status = "aborted_user"
        error = "stopped by user"

    blind = [f.p for f in forecasts if f.round == 0]
    final_ids = sorted(latest)
    emit(
        "run_finished",
        status=status,
        error=error,
        final_price=lmsr.market_price(market),
        blind_average=sum(blind) / len(blind) if blind else None,
        reputation_weighted_average=(
            weighted_mean(
                [latest[i].p for i in final_ids],
                [next(s.agent.reputation for s in active if s.agent.id == i) for i in final_ids],
            )
            if final_ids
            else None
        ),
        spent_usd=budget.spent_usd,
        llm_calls=budget.calls,
        cached_calls=budget.cached_calls,
        n_trades=len(trades),
        n_failures=len(failures),
    )

    return SimulationResult(
        run_id=run_id,
        question=question,
        status=status,
        started_at=started_at,
        finished_at=clock(),
        market=market,
        price_path=price_path,
        forecasts=sorted(forecasts, key=lambda f: (f.round, f.agent_id)),
        trades=trades,
        positions=positions,
        bankrolls_start=bankrolls_start,
        bankrolls_end=bankrolls,
        participants=[s.agent.id for s in active],
        excluded_agents=excluded,
        failures=failures,
        budget=budget,
        error=error,
        mode="market_informed" if external else "independent",
        final_beliefs=dict(latest),
        reputations={s.agent.id: s.agent.reputation for s in active},
    )


def _hold_reason(p: float, q: float, bankroll: float) -> str:
    if bankroll <= 0:
        return "no cash left"
    if abs(p - q) < 1e-9:
        return "belief equals the market price"
    return "edge too small: stake would be below the minimum"

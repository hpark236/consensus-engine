"""SQLite persistence via SQLModel. Plain column types throughout so the schema can move to
Postgres later; JSON blobs are stored as text. Timestamps are stored as UTC.

Forecasts and trades are append-only: the engine has no update/delete path for them, and on
SQLite triggers reject UPDATE and DELETE outright. (Postgres equivalent: a trigger or
REVOKE UPDATE, DELETE on those tables.)

"Settlement" moves simulated credits from positions back into agent bankrolls. There is no
real money anywhere in this schema.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import UniqueConstraint, event, text
from sqlmodel import Field, Session, SQLModel, create_engine, select

from consensus_engine.config import EngineConfig
from consensus_engine.models import Agent, Question, Resolution, utcnow
from consensus_engine.scoring import (
    CalibrationBucket,
    brier,
    calibration_buckets,
    log_loss,
    reputation_weight,
)
from consensus_engine.simulation import SimulationResult

RUN_SCORE_SOURCES = ("market", "reputation_weighted", "blind_average")


# --------------------------------------------------------------------------- tables


class QuestionRow(SQLModel, table=True):
    __tablename__ = "questions"
    id: str = Field(primary_key=True)
    text: str
    resolution_criteria: str
    context: str = ""
    resolves_at: date
    created_at: datetime


class AgentRow(SQLModel, table=True):
    __tablename__ = "agents"
    id: str = Field(primary_key=True)
    model: str
    persona: str
    bankroll: float
    reputation: float = 1.0
    created_at: datetime
    updated_at: datetime


class RunRow(SQLModel, table=True):
    __tablename__ = "runs"
    id: str = Field(primary_key=True)
    question_id: str = Field(foreign_key="questions.id", index=True)
    provider: str
    status: str
    error: str | None = None
    started_at: datetime
    finished_at: datetime
    b: float
    q_yes: float
    q_no: float
    final_price: float
    blind_average: float | None
    reputation_weighted_average: float | None
    n_agents: int
    excluded_agents_json: str = "[]"
    failures_json: str = "[]"
    price_path_json: str = "[]"
    settings_json: str = "{}"
    cost_usd: float = 0.0
    llm_calls: int = 0
    cached_calls: int = 0


class ForecastRow(SQLModel, table=True):
    __tablename__ = "forecasts"
    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="runs.id", index=True)
    question_id: str = Field(index=True)
    agent_id: str = Field(index=True)
    model: str
    persona: str
    round: int
    p: float
    confidence: str
    rationale: str
    market_price_seen: float | None = None
    leakage_flag: bool = False
    created_at: datetime


class TradeRow(SQLModel, table=True):
    __tablename__ = "trades"
    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="runs.id", index=True)
    question_id: str
    agent_id: str = Field(index=True)
    round: int
    side: str
    shares: float
    cost: float
    price_before: float
    price_after: float
    created_at: datetime


class PositionRow(SQLModel, table=True):
    __tablename__ = "positions"
    run_id: str = Field(foreign_key="runs.id", primary_key=True)
    agent_id: str = Field(primary_key=True)
    yes_shares: float = 0.0
    no_shares: float = 0.0
    cost_paid: float = 0.0
    settled: bool = False
    payout: float | None = None


class ResolutionRow(SQLModel, table=True):
    __tablename__ = "resolutions"
    question_id: str = Field(foreign_key="questions.id", primary_key=True)
    outcome: bool
    resolved_at: datetime
    note: str = ""


class AgentScoreRow(SQLModel, table=True):
    __tablename__ = "agent_scores"
    __table_args__ = (UniqueConstraint("run_id", "agent_id"),)
    id: int | None = Field(default=None, primary_key=True)
    question_id: str = Field(index=True)
    run_id: str
    agent_id: str = Field(index=True)
    p: float
    outcome: bool
    brier: float
    log_loss: float
    leakage_flag: bool = False
    created_at: datetime


class RunScoreRow(SQLModel, table=True):
    __tablename__ = "run_scores"
    __table_args__ = (UniqueConstraint("run_id", "source"),)
    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(index=True)
    question_id: str
    source: str  # market | reputation_weighted | blind_average
    p: float
    outcome: bool
    brier: float
    log_loss: float
    created_at: datetime


_APPEND_ONLY = ("forecasts", "trades")


def _install_append_only_triggers(engine) -> None:
    with engine.begin() as conn:
        for table in _APPEND_ONLY:
            for op in ("UPDATE", "DELETE"):
                conn.execute(
                    text(
                        f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} "
                        f"BEFORE {op} ON {table} BEGIN "
                        f"SELECT RAISE(ABORT, '{table} are append-only'); END"
                    )
                )


# --------------------------------------------------------------------------- reports


class StoreError(RuntimeError):
    pass


@dataclass
class AgentSettlement:
    agent_id: str
    run_id: str
    p: float
    brier: float
    log_loss: float
    payout: float
    bankroll_after: float
    reputation_after: float
    leakage_flag: bool


@dataclass
class ResolutionReport:
    question_id: str
    outcome: bool
    run_scores: list[RunScoreRow]
    agents: list[AgentSettlement]


# --------------------------------------------------------------------------- store


class Store:
    def __init__(self, path: Path | str) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{path}")
        event.listen(self.engine, "connect", _enable_foreign_keys)
        SQLModel.metadata.create_all(self.engine)
        _install_append_only_triggers(self.engine)

    def session(self) -> Session:
        return Session(self.engine, expire_on_commit=False)

    # questions ---------------------------------------------------------------

    def upsert_question(self, q: Question) -> None:
        """Insert a question; an existing id must match on text, criteria and date."""
        with self.session() as s:
            row = s.get(QuestionRow, q.id)
            if row is None:
                s.add(QuestionRow(**q.model_dump(exclude={"external_refs"})))
                s.commit()
                return
            same = (
                row.text == q.text
                and row.resolution_criteria == q.resolution_criteria
                and row.resolves_at == q.resolves_at
            )
            if not same:
                raise StoreError(
                    f"question {q.id!r} already exists with different text, criteria or date; "
                    "give the changed question a new id"
                )

    def get_question(self, question_id: str) -> Question | None:
        with self.session() as s:
            row = s.get(QuestionRow, question_id)
            return Question.model_validate(row.model_dump()) if row else None

    # agents ------------------------------------------------------------------

    def ensure_agents(self, config: EngineConfig) -> dict[str, Agent]:
        """Load roster agents, creating any new ones with the initial bankroll."""
        now = utcnow()
        out: dict[str, Agent] = {}
        with self.session() as s:
            for entry in config.roster():
                aid = Agent.make_id(entry.model, entry.persona)
                row = s.get(AgentRow, aid)
                if row is None:
                    row = AgentRow(
                        id=aid,
                        model=entry.model,
                        persona=entry.persona,
                        bankroll=config.settings.market.initial_bankroll,
                        created_at=now,
                        updated_at=now,
                    )
                    s.add(row)
                out[aid] = Agent(
                    id=aid,
                    model=row.model,
                    persona=row.persona,
                    bankroll=row.bankroll,
                    reputation=row.reputation,
                )
            s.commit()
        return out

    def get_agent(self, agent_id: str) -> AgentRow | None:
        with self.session() as s:
            return s.get(AgentRow, agent_id)

    # runs --------------------------------------------------------------------

    def runs_for_question(self, question_id: str) -> list[RunRow]:
        with self.session() as s:
            return list(
                s.exec(
                    select(RunRow)
                    .where(RunRow.question_id == question_id)
                    .order_by(RunRow.started_at)
                )
            )

    def save_run(self, result: SimulationResult, provider: str, settings_json: str) -> None:
        """Persist a run, its forecasts, trades and positions, and apply bankroll changes."""
        now = utcnow()
        with self.session() as s:
            s.add(
                RunRow(
                    id=result.run_id,
                    question_id=result.question.id,
                    provider=provider,
                    status=result.status,
                    error=result.error,
                    started_at=result.started_at,
                    finished_at=result.finished_at,
                    b=result.market.b,
                    q_yes=result.market.q_yes,
                    q_no=result.market.q_no,
                    final_price=result.final_price,
                    blind_average=result.blind_average,
                    reputation_weighted_average=result.reputation_weighted_average,
                    n_agents=len(result.participants),
                    excluded_agents_json=json.dumps(result.excluded_agents),
                    failures_json=json.dumps([f.__dict__ for f in result.failures]),
                    price_path_json=json.dumps(result.price_path),
                    settings_json=settings_json,
                    cost_usd=result.budget.spent_usd,
                    llm_calls=result.budget.calls,
                    cached_calls=result.budget.cached_calls,
                )
            )
            s.flush()
            s.add_all(ForecastRow(**f.model_dump()) for f in result.forecasts)
            s.add_all(TradeRow(**t.model_dump()) for t in result.trades)
            for pos in result.positions.values():
                if pos.yes_shares or pos.no_shares:
                    s.add(PositionRow(run_id=result.run_id, **pos.model_dump()))
            for aid in result.participants:
                spent = result.bankrolls_start[aid] - result.bankrolls_end[aid]
                if spent:
                    row = s.get(AgentRow, aid)
                    row.bankroll = max(row.bankroll - spent, 0.0)
                    row.updated_at = now
                    s.add(row)
            s.commit()

    def forecasts_for_run(self, run_id: str) -> list[ForecastRow]:
        with self.session() as s:
            return list(
                s.exec(
                    select(ForecastRow)
                    .where(ForecastRow.run_id == run_id)
                    .order_by(ForecastRow.round, ForecastRow.agent_id)
                )
            )

    def trades_for_run(self, run_id: str) -> list[TradeRow]:
        with self.session() as s:
            return list(s.exec(select(TradeRow).where(TradeRow.run_id == run_id)))

    # resolution --------------------------------------------------------------

    def get_resolution(self, question_id: str) -> ResolutionRow | None:
        with self.session() as s:
            return s.get(ResolutionRow, question_id)

    def resolve(self, resolution: Resolution) -> ResolutionReport:
        """Record the outcome, settle positions into bankrolls, score, update reputation."""
        qid, outcome, now = resolution.question_id, resolution.outcome, utcnow()
        with self.session() as s:
            if s.get(QuestionRow, qid) is None:
                raise StoreError(f"unknown question {qid!r}")
            if s.get(ResolutionRow, qid) is not None:
                raise StoreError(f"question {qid!r} is already resolved")
            runs = list(
                s.exec(select(RunRow).where(RunRow.question_id == qid).order_by(RunRow.started_at))
            )
            if not runs:
                raise StoreError(f"question {qid!r} has no runs to resolve")
            s.add(ResolutionRow(**resolution.model_dump()))

            # settle positions (simulated credits back into bankrolls)
            payouts: dict[tuple[str, str], float] = {}
            positions = s.exec(
                select(PositionRow).where(
                    PositionRow.run_id.in_([r.id for r in runs]),  # type: ignore[union-attr]
                    PositionRow.settled == False,  # noqa: E712
                )
            )
            for pos in positions:
                payout = pos.yes_shares if outcome else pos.no_shares
                pos.settled, pos.payout = True, payout
                agent = s.get(AgentRow, pos.agent_id)
                agent.bankroll += payout
                agent.updated_at = now
                payouts[(pos.run_id, pos.agent_id)] = payout
                s.add_all([pos, agent])

            # engine-level scores per run
            run_scores = []
            for run in runs:
                for source, p in zip(
                    RUN_SCORE_SOURCES,
                    (run.final_price, run.reputation_weighted_average, run.blind_average),
                    strict=True,
                ):
                    if p is None:
                        continue
                    row = RunScoreRow(
                        run_id=run.id,
                        question_id=qid,
                        source=source,
                        p=p,
                        outcome=outcome,
                        brier=brier(p, outcome),
                        log_loss=log_loss(p, outcome),
                        created_at=now,
                    )
                    s.add(row)
                    run_scores.append(row)

            # per-agent scores on each agent's final forecast in each run
            agent_scores = []
            for run in runs:
                finals: dict[str, ForecastRow] = {}
                for f in s.exec(select(ForecastRow).where(ForecastRow.run_id == run.id)):
                    if f.agent_id not in finals or f.round > finals[f.agent_id].round:
                        finals[f.agent_id] = f
                for f in finals.values():
                    row = AgentScoreRow(
                        question_id=qid,
                        run_id=run.id,
                        agent_id=f.agent_id,
                        p=f.p,
                        outcome=outcome,
                        brier=brier(f.p, outcome),
                        log_loss=log_loss(f.p, outcome),
                        leakage_flag=f.leakage_flag,
                        created_at=now,
                    )
                    s.add(row)
                    agent_scores.append(row)
            s.flush()

            # reputation from each agent's full uncontaminated history
            settlements = []
            for score in agent_scores:
                agent = s.get(AgentRow, score.agent_id)
                agent.reputation = reputation_weight(_reputation_history(s, score.agent_id))
                agent.updated_at = now
                s.add(agent)
                settlements.append(
                    AgentSettlement(
                        agent_id=score.agent_id,
                        run_id=score.run_id,
                        p=score.p,
                        brier=score.brier,
                        log_loss=score.log_loss,
                        payout=payouts.get((score.run_id, score.agent_id), 0.0),
                        bankroll_after=agent.bankroll,
                        reputation_after=agent.reputation,
                        leakage_flag=score.leakage_flag,
                    )
                )
            s.commit()
        settlements.sort(key=lambda a: a.log_loss)
        return ResolutionReport(qid, outcome, run_scores, settlements)

    # calibration -------------------------------------------------------------

    def engine_calibration(
        self, source: str = "market", n_buckets: int = 10
    ) -> tuple[int, list[CalibrationBucket]]:
        with self.session() as s:
            rows = list(s.exec(select(RunScoreRow).where(RunScoreRow.source == source)))
        return len(rows), calibration_buckets([(r.p, r.outcome) for r in rows], n_buckets)

    def agent_calibration(
        self, agent_id: str, n_buckets: int = 10
    ) -> tuple[int, list[CalibrationBucket]]:
        with self.session() as s:
            rows = list(
                s.exec(
                    select(AgentScoreRow).where(
                        AgentScoreRow.agent_id == agent_id,
                        AgentScoreRow.leakage_flag == False,  # noqa: E712
                    )
                )
            )
        return len(rows), calibration_buckets([(r.p, r.outcome) for r in rows], n_buckets)


def _reputation_history(s: Session, agent_id: str) -> list[float]:
    """One log loss per resolved question (latest run wins), contaminated forecasts excluded."""
    rows = s.exec(
        select(AgentScoreRow)
        .where(
            AgentScoreRow.agent_id == agent_id,
            AgentScoreRow.leakage_flag == False,  # noqa: E712
        )
        .order_by(AgentScoreRow.id)
    )
    per_question: dict[str, float] = {}
    for r in rows:
        per_question[r.question_id] = r.log_loss
    return list(per_question.values())


def _enable_foreign_keys(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys = ON")
    cur.close()

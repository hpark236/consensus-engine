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
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import UniqueConstraint, event, text
from sqlmodel import Field, Session, SQLModel, create_engine, select

from consensus_engine.config import EngineConfig
from consensus_engine.marketdata.models import ExternalMarket, ExternalQuote
from consensus_engine.models import Agent, ExternalRef, Question, Resolution, utcnow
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
    mode: str = "independent"  # independent | market_informed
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
    reasoning: str | None = None
    cost_usd: float = 0.0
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
    belief: float | None = None
    bankroll_before: float | None = None
    full_kelly: float | None = None
    stake: float | None = None
    capped_at_belief: bool | None = None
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
    mode: str = "independent"
    p: float
    outcome: bool
    brier: float
    log_loss: float
    created_at: datetime


class ExternalRefRow(SQLModel, table=True):
    """A confirmed question -> external market link. Only written after explicit confirmation."""

    __tablename__ = "external_refs"
    question_id: str = Field(foreign_key="questions.id", primary_key=True)
    source: str = Field(primary_key=True)
    market_id: str = Field(primary_key=True)
    note: str = ""
    confirmed_at: datetime


class ExternalMarketRow(SQLModel, table=True):
    __tablename__ = "external_markets"
    source: str = Field(primary_key=True)
    id: str = Field(primary_key=True)
    title: str
    resolution_criteria: str
    close_date: datetime | None = None
    status: str
    outcome: bool | None = None
    multi_outcome: bool = False
    url: str | None = None
    meta_json: str = "{}"
    fetched_at: datetime


class ExternalQuoteRow(SQLModel, table=True):
    """Observed public prices. Append-only, like forecasts."""

    __tablename__ = "external_quotes"
    id: int | None = Field(default=None, primary_key=True)
    source: str = Field(index=True)
    market_id: str = Field(index=True)
    question_id: str | None = Field(default=None, index=True)
    run_id: str | None = Field(default=None, index=True)
    phase: str = "snapshot"  # run_start | run_end | snapshot
    timestamp: datetime
    midpoint: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    last_price: float | None = None
    volume: float | None = None
    liquidity_usd: float | None = None
    open_interest: float | None = None


class ExternalScoreRow(SQLModel, table=True):
    """An external venue's price scored with the same rules as the engine."""

    __tablename__ = "external_scores"
    __table_args__ = (UniqueConstraint("run_id", "source", "market_id"),)
    id: int | None = Field(default=None, primary_key=True)
    question_id: str = Field(index=True)
    run_id: str
    mode: str = "independent"
    source: str
    market_id: str
    forecast_at: datetime
    quote_at: datetime
    p: float
    outcome: bool
    brier: float
    log_loss: float
    created_at: datetime


_APPEND_ONLY = ("forecasts", "trades", "external_quotes")

# Columns added after phase 1; create_all does not alter existing tables.
_ADDED_COLUMNS = (
    ("runs", "mode", "TEXT NOT NULL DEFAULT 'independent'"),
    ("run_scores", "mode", "TEXT NOT NULL DEFAULT 'independent'"),
    ("forecasts", "reasoning", "TEXT"),
    ("forecasts", "cost_usd", "FLOAT NOT NULL DEFAULT 0"),
    ("trades", "belief", "FLOAT"),
    ("trades", "bankroll_before", "FLOAT"),
    ("trades", "full_kelly", "FLOAT"),
    ("trades", "stake", "FLOAT"),
    ("trades", "capped_at_belief", "BOOLEAN"),
)


def _add_missing_columns(engine) -> None:
    with engine.begin() as conn:
        for table, column, ddl in _ADDED_COLUMNS:
            existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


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
    external_scores: list[ExternalScoreRow] = field(default_factory=list)
    external_skipped: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- store


class Store:
    def __init__(self, path: Path | str, *, max_quote_staleness_hours: float = 6.0) -> None:
        self.max_staleness = timedelta(hours=max_quote_staleness_hours)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{path}")
        event.listen(self.engine, "connect", _enable_foreign_keys)
        SQLModel.metadata.create_all(self.engine)
        _add_missing_columns(self.engine)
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
                self._add_yaml_refs(q)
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
                    mode=result.mode,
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
                        mode=run.mode,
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
        ext_scores, skipped = self._score_external(qid, outcome, runs, now)
        return ResolutionReport(qid, outcome, run_scores, settlements, ext_scores, skipped)

    def _score_external(
        self, qid: str, outcome: bool, runs: list[RunRow], now: datetime
    ) -> tuple[list[ExternalScoreRow], list[str]]:
        """Score each linked market's quote closest to each run's forecast time."""
        scores, skipped = [], []
        refs = self.external_refs(qid)
        with self.session() as s:
            for run in runs:
                for ref in refs:
                    quote = self.closest_quote(
                        ref.source, ref.market_id, run.finished_at, self.max_staleness
                    )
                    if quote is None or quote.probability is None:
                        skipped.append(
                            f"{ref.source}:{ref.market_id} for run {run.id[:8]}: no quote within"
                            f" {self.max_staleness.total_seconds() / 3600:g}h"
                        )
                        continue
                    p = min(max(quote.probability, 0.0), 1.0)
                    row = ExternalScoreRow(
                        question_id=qid,
                        run_id=run.id,
                        mode=run.mode,
                        source=ref.source,
                        market_id=ref.market_id,
                        forecast_at=run.finished_at,
                        quote_at=quote.timestamp,
                        p=p,
                        outcome=outcome,
                        brier=brier(p, outcome),
                        log_loss=log_loss(p, outcome),
                        created_at=now,
                    )
                    s.add(row)
                    scores.append(row)
            s.commit()
        return scores, skipped

    # external markets ----------------------------------------------------------

    def _add_yaml_refs(self, q: Question) -> None:
        existing = {(r.source, r.market_id) for r in self.external_refs(q.id)}
        for ref in q.external_refs:
            if (ref.source, ref.market_id) not in existing:
                self.add_external_ref(q.id, ref)

    def add_external_ref(self, question_id: str, ref: ExternalRef) -> bool:
        """Save a confirmed link. Returns False if it already existed."""
        with self.session() as s:
            if s.get(QuestionRow, question_id) is None:
                raise StoreError(f"unknown question {question_id!r}")
            if s.get(ExternalRefRow, (question_id, ref.source, ref.market_id)) is not None:
                return False
            s.add(
                ExternalRefRow(
                    question_id=question_id,
                    source=ref.source,
                    market_id=ref.market_id,
                    note=ref.note,
                    confirmed_at=utcnow(),
                )
            )
            s.commit()
            return True

    def external_refs(self, question_id: str) -> list[ExternalRef]:
        with self.session() as s:
            rows = s.exec(
                select(ExternalRefRow)
                .where(ExternalRefRow.question_id == question_id)
                .order_by(ExternalRefRow.confirmed_at)
            )
            return [ExternalRef(source=r.source, market_id=r.market_id, note=r.note) for r in rows]

    def linked_question_ids(self, unresolved_only: bool = True) -> list[str]:
        with self.session() as s:
            ids = sorted({r.question_id for r in s.exec(select(ExternalRefRow))})
            if unresolved_only:
                ids = [i for i in ids if s.get(ResolutionRow, i) is None]
            return ids

    def save_external_market(self, m: ExternalMarket) -> None:
        with self.session() as s:
            row = s.get(ExternalMarketRow, (m.source, m.id)) or ExternalMarketRow(
                source=m.source,
                id=m.id,
                title=m.title,
                resolution_criteria=m.resolution_criteria,
                status=m.status,
                fetched_at=utcnow(),
            )
            row.title, row.resolution_criteria = m.title, m.resolution_criteria
            row.close_date, row.status, row.outcome = m.close_date, m.status, m.outcome
            row.multi_outcome, row.url = m.multi_outcome, m.url
            row.meta_json, row.fetched_at = json.dumps(m.meta), utcnow()
            s.add(row)
            s.commit()

    def get_external_market(self, source: str, market_id: str) -> ExternalMarketRow | None:
        with self.session() as s:
            return s.get(ExternalMarketRow, (source, market_id))

    def save_quotes(
        self,
        quotes: list[ExternalQuote],
        *,
        question_id: str | None = None,
        run_id: str | None = None,
        phase: str = "snapshot",
    ) -> None:
        with self.session() as s:
            s.add_all(
                ExternalQuoteRow(
                    question_id=question_id, run_id=run_id, phase=phase, **q.model_dump()
                )
                for q in quotes
            )
            s.commit()

    def quotes(self, source: str, market_id: str) -> list[ExternalQuote]:
        with self.session() as s:
            rows = s.exec(
                select(ExternalQuoteRow)
                .where(ExternalQuoteRow.source == source, ExternalQuoteRow.market_id == market_id)
                .order_by(ExternalQuoteRow.timestamp)
            )
            return [_quote(r) for r in rows]

    def closest_quote(
        self, source: str, market_id: str, at: datetime, max_staleness: timedelta
    ) -> ExternalQuote | None:
        at = as_utc(at)
        best = min(
            self.quotes(source, market_id),
            key=lambda q: abs(as_utc(q.timestamp) - at),
            default=None,
        )
        if best is None or abs(as_utc(best.timestamp) - at) > max_staleness:
            return None
        return best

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


def as_utc(dt: datetime) -> datetime:
    """SQLite drops tzinfo; every stored timestamp is UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _quote(r: ExternalQuoteRow) -> ExternalQuote:
    return ExternalQuote(
        source=r.source,
        market_id=r.market_id,
        timestamp=as_utc(r.timestamp),
        midpoint=r.midpoint,
        best_bid=r.best_bid,
        best_ask=r.best_ask,
        spread=r.spread,
        last_price=r.last_price,
        volume=r.volume,
        liquidity_usd=r.liquidity_usd,
        open_interest=r.open_interest,
    )

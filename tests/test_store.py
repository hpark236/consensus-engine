import asyncio
import math
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from consensus_engine import lmsr
from consensus_engine.config import EngineConfig
from consensus_engine.llm import MockProvider
from consensus_engine.models import Question, Resolution
from consensus_engine.simulation import build_agent_specs, run_simulation
from consensus_engine.store import Store, StoreError

QUESTION = Question(
    id="q-store",
    text="Will the store work?",
    resolution_criteria="It works.",
    resolves_at=date(2026, 12, 31),
)


def make_config(policy="exclude"):
    return EngineConfig(
        models=[
            {
                "id": "m0",
                "knowledge_cutoff": "2026-01-01",
                "input_usd_per_mtok": 1,
                "output_usd_per_mtok": 1,
            },
            {
                "id": "m1",
                "knowledge_cutoff": "2026-03-01",
                "input_usd_per_mtok": 1,
                "output_usd_per_mtok": 1,
            },
        ],
        personas=[
            {"id": "stat", "name": "S", "instructions": "Use base rates."},
            {"id": "contra", "name": "C", "instructions": "Be contrarian."},
        ],
        settings={
            "market": {"liquidity_b": 50.0, "initial_bankroll": 1000.0, "kelly_fraction": 0.5},
            "simulation": {"rounds": 2},
            "leakage": {"policy": policy},
        },
    )


def run_and_save(store, cfg, question=QUESTION, run_id="run-1", started=12):
    store.upsert_question(question)
    agents = store.ensure_agents(cfg)
    specs = build_agent_specs(cfg, agents)
    clock = lambda: datetime(2026, 10, 13, started, tzinfo=UTC)  # noqa: E731
    result = asyncio.run(
        run_simulation(question, specs, MockProvider(), cfg.settings, run_id=run_id, clock=clock)
    )
    store.save_run(result, "mock", cfg.settings.model_dump_json())
    return result


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite")


def test_save_run_persists_everything(store):
    cfg = make_config()
    res = run_and_save(store, cfg)
    assert len(store.forecasts_for_run("run-1")) == len(res.forecasts)
    assert len(store.trades_for_run("run-1")) == len(res.trades)
    (run,) = store.runs_for_question(QUESTION.id)
    assert run.final_price == pytest.approx(res.final_price)
    assert run.status == "completed"
    for aid, end in res.bankrolls_end.items():
        assert store.get_agent(aid).bankroll == pytest.approx(end)


def test_bankrolls_persist_across_questions(store):
    cfg = make_config()
    res1 = run_and_save(store, cfg)
    q2 = QUESTION.model_copy(update={"id": "q-two", "text": "Another?"})
    res2 = run_and_save(store, cfg, question=q2, run_id="run-2")
    for aid in res2.participants:
        assert res2.bankrolls_start[aid] == pytest.approx(res1.bankrolls_end[aid])


def test_forecasts_and_trades_are_append_only(store):
    run_and_save(store, make_config())
    with store.engine.begin() as conn, pytest.raises(DatabaseError, match="append-only"):
        conn.execute(text("UPDATE forecasts SET p = 0.5"))
    with store.engine.begin() as conn, pytest.raises(DatabaseError, match="append-only"):
        conn.execute(text("DELETE FROM trades"))


def test_question_id_reuse_with_different_content_rejected(store):
    store.upsert_question(QUESTION)
    store.upsert_question(QUESTION)  # identical is fine
    with pytest.raises(StoreError, match="already exists"):
        store.upsert_question(QUESTION.model_copy(update={"text": "changed"}))


def test_resolve_settles_scores_and_updates_reputation(store):
    cfg = make_config()
    res = run_and_save(store, cfg)
    report = store.resolve(Resolution(question_id=QUESTION.id, outcome=True))

    assert {r.source for r in report.run_scores} == {
        "market",
        "reputation_weighted",
        "blind_average",
    }
    market_score = next(r for r in report.run_scores if r.source == "market")
    assert market_score.brier == pytest.approx((res.final_price - 1) ** 2)

    for a in report.agents:
        pos = res.positions[a.agent_id]
        assert a.payout == pytest.approx(pos.yes_shares)
        assert a.bankroll_after == pytest.approx(res.bankrolls_end[a.agent_id] + pos.yes_shares)
        assert a.reputation_after == pytest.approx(store.get_agent(a.agent_id).reputation)
        assert a.p == pytest.approx(res.final_beliefs[a.agent_id].p)
    # better forecasters (lower log loss) end with higher reputation
    assert report.agents[0].reputation_after >= report.agents[-1].reputation_after
    assert report.agents[0].reputation_after != report.agents[-1].reputation_after

    # agents in aggregate lose at most the market maker's bound
    total_paid = sum(t.cost for t in res.trades)
    total_payout = sum(a.payout for a in report.agents)
    mm_loss = lmsr.market_maker_loss(res.market.q_yes, res.market.q_no, res.market.b, True)
    assert total_payout - total_paid == pytest.approx(mm_loss)
    assert mm_loss <= res.market.b * math.log(2) + 1e-9


def test_resolve_guards(store):
    with pytest.raises(StoreError, match="unknown question"):
        store.resolve(Resolution(question_id="nope", outcome=True))
    store.upsert_question(QUESTION)
    with pytest.raises(StoreError, match="no runs"):
        store.resolve(Resolution(question_id=QUESTION.id, outcome=True))
    run_and_save(store, make_config())
    store.resolve(Resolution(question_id=QUESTION.id, outcome=False))
    with pytest.raises(StoreError, match="already resolved"):
        store.resolve(Resolution(question_id=QUESTION.id, outcome=True))


def test_leakage_flagged_forecasts_do_not_earn_reputation(store):
    cfg = make_config(policy="flag")
    old_q = QUESTION.model_copy(update={"id": "q-old", "resolves_at": date(2026, 2, 1)})
    run_and_save(store, cfg, question=old_q)
    report = store.resolve(Resolution(question_id="q-old", outcome=True))
    for a in report.agents:
        if a.agent_id.startswith("m1::"):
            assert a.leakage_flag
            assert a.reputation_after == 1.0  # no clean history
        else:
            assert not a.leakage_flag
            assert a.reputation_after != 1.0


def test_calibration_queries(store):
    run_and_save(store, make_config())
    store.resolve(Resolution(question_id=QUESTION.id, outcome=True))
    n, buckets = store.engine_calibration("market")
    assert n == 1 and sum(b.count for b in buckets) == 1
    n_agent, _ = store.agent_calibration("m0::stat")
    assert n_agent == 1


def test_audit_fields_persist(store):
    cfg = make_config()
    res = run_and_save(store, cfg)
    t = store.trades_for_run("run-1")[0]
    assert t.belief == pytest.approx(res.trades[0].belief)
    assert t.bankroll_before == pytest.approx(res.trades[0].bankroll_before)
    assert t.full_kelly is not None and t.stake is not None and t.capped_at_belief is not None
    f = store.forecasts_for_run("run-1")[0]
    assert f.cost_usd > 0 and f.reasoning is None

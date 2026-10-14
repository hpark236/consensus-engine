import asyncio

import pytest

from consensus_engine.llm import MockProvider
from consensus_engine.runner import RunOverrides, RunRejected, execute_run, prepare_run
from consensus_engine.store import Store
from tests.test_store import QUESTION, make_config


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "r.sqlite")


def test_agent_subset_and_overrides(store):
    cfg = make_config()
    ids = [f"{r.model}::{r.persona}" for r in cfg.roster()][:2]
    prepared = prepare_run(
        store, cfg, QUESTION, RunOverrides(rounds=1, liquidity_b=500.0, agent_ids=ids)
    )
    assert [s.agent.id for s in prepared.specs] == ids
    assert prepared.settings.simulation.rounds == 1
    assert prepared.settings.market.liquidity_b == 500.0
    assert cfg.settings.market.liquidity_b != 500.0  # config itself untouched

    events = []
    outcome = asyncio.run(execute_run(store, prepared, MockProvider(), {}, on_event=events.append))
    assert outcome.result.participants == ids
    (run,) = store.runs_for_question(QUESTION.id)
    assert run.b == 500.0 and run.id == prepared.run_id
    assert events[0]["type"] == "run_started"


@pytest.mark.parametrize(
    "overrides,message",
    [
        (RunOverrides(rounds=0), "rounds"),
        (RunOverrides(budget_usd=0), "budget"),
        (RunOverrides(kelly_fraction=1.5), "Kelly"),
        (RunOverrides(agent_ids=["nobody"]), "unknown agents"),
        (RunOverrides(agent_ids=[]), "at least one"),
        (RunOverrides(market_informed=True), "linked market"),
    ],
)
def test_rejections(store, overrides, message):
    with pytest.raises(RunRejected, match=message):
        prepare_run(store, make_config(), QUESTION, overrides)


def test_rerun_is_opt_in(store):
    cfg = make_config()
    prepared = prepare_run(store, cfg, QUESTION)
    asyncio.run(execute_run(store, prepared, MockProvider(), {}))
    with pytest.raises(RunRejected, match="already has a run"):
        prepare_run(store, cfg, QUESTION)
    assert prepare_run(store, cfg, QUESTION, rerun=True).run_id != prepared.run_id

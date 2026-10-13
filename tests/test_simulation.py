import asyncio
from datetime import UTC, date, datetime

import pytest

from consensus_engine import lmsr
from consensus_engine.config import EngineConfig
from consensus_engine.leakage import is_contaminated
from consensus_engine.llm import MockProvider
from consensus_engine.models import Agent, Question, Side
from consensus_engine.simulation import build_agent_specs, run_simulation

QUESTION = Question(
    id="q-sim",
    text="Will the test pass?",
    resolution_criteria="It passes.",
    resolves_at=date(2026, 12, 31),
)


def make_config(rounds=2, policy="exclude", budget=10.0, cutoffs=("2026-01-01", "2026-02-01")):
    return EngineConfig(
        models=[
            {
                "id": f"m{i}",
                "knowledge_cutoff": c,
                "input_usd_per_mtok": 1.0,
                "output_usd_per_mtok": 1.0,
            }
            for i, c in enumerate(cutoffs)
        ],
        personas=[
            {"id": "stat", "name": "S", "instructions": "Use base rates."},
            {"id": "contra", "name": "C", "instructions": "Be contrarian."},
        ],
        settings={
            "market": {"liquidity_b": 50.0, "initial_bankroll": 1000.0, "kelly_fraction": 0.5},
            "simulation": {"rounds": rounds},
            "leakage": {"policy": policy},
            "budget": {"max_usd_per_run": budget},
        },
    )


def make_agents(cfg, bankroll=1000.0, reputation=None):
    reputation = reputation or {}
    agents = {}
    for r in cfg.roster():
        aid = Agent.make_id(r.model, r.persona)
        agents[aid] = Agent(
            id=aid,
            model=r.model,
            persona=r.persona,
            bankroll=bankroll,
            reputation=reputation.get(aid, 1.0),
        )
    return agents


def simulate(cfg, provider=None, question=QUESTION, agents=None):
    specs = build_agent_specs(cfg, agents or make_agents(cfg))
    clock = lambda: datetime(2026, 10, 13, 12, tzinfo=UTC)  # noqa: E731
    return asyncio.run(
        run_simulation(
            question, specs, provider or MockProvider(), cfg.settings, run_id="r1", clock=clock
        )
    )


def test_full_run_shapes_and_blind_round():
    cfg = make_config(rounds=2)
    mock = MockProvider()
    res = simulate(cfg, mock)
    n = len(cfg.roster())
    assert res.status == "completed"
    assert len(res.forecasts) == n * 3
    assert all(f.market_price_seen is None for f in res.forecasts if f.round == 0)
    assert all(f.market_price_seen is not None for f in res.forecasts if f.round > 0)
    # blind-round prompts never contain a price or a bankroll
    blind_calls = mock.calls[:n]
    for _, msgs in blind_calls:
        assert "Current market price" not in msgs[-1]["content"]
    assert res.trades, "agents with diverse beliefs should trade"
    assert 0 < res.final_price < 1
    assert res.blind_average == pytest.approx(sum(f.p for f in res.forecasts if f.round == 0) / n)


def test_accounting_is_conserved():
    cfg = make_config(rounds=3)
    res = simulate(cfg)
    total_cost = sum(t.cost for t in res.trades)
    assert total_cost == pytest.approx(
        lmsr.cost(res.market.q_yes, res.market.q_no, res.market.b) - lmsr.cost(0, 0, res.market.b)
    )
    for aid in res.participants:
        spent = sum(t.cost for t in res.trades if t.agent_id == aid)
        assert res.bankrolls_start[aid] - res.bankrolls_end[aid] == pytest.approx(spent)
        assert res.positions[aid].cost_paid == pytest.approx(spent)
        assert res.bankrolls_end[aid] >= 0
    yes = sum(t.shares for t in res.trades if t.side is Side.YES)
    assert res.market.q_yes == pytest.approx(yes)


def test_trades_never_push_price_past_belief():
    cfg = make_config(rounds=3)
    res = simulate(cfg)
    beliefs = {(f.agent_id, f.round): f.p for f in res.forecasts}
    for t in res.trades:
        p = beliefs[(t.agent_id, t.round)]
        if t.side is Side.YES:
            assert t.price_before < t.price_after <= p + 1e-9
        else:
            assert t.price_before > t.price_after >= p - 1e-9


def test_deterministic():
    cfg = make_config(rounds=2)
    a, b = simulate(cfg), simulate(cfg)
    assert a.price_path == b.price_path
    assert [t.agent_id for t in a.trades] == [t.agent_id for t in b.trades]


def test_reputation_weighting():
    cfg = make_config(rounds=1)
    target = Agent.make_id("m0", "stat")
    res = simulate(cfg, agents=make_agents(cfg, reputation={target: 1000.0}))
    assert res.reputation_weighted_average == pytest.approx(res.final_beliefs[target].p, abs=0.01)
    plain = simulate(cfg)
    finals = [f.p for f in plain.final_beliefs.values()]
    assert plain.reputation_weighted_average == pytest.approx(sum(finals) / len(finals))


def test_malformed_model_is_skipped_not_fatal():
    cfg = make_config(rounds=1)

    def script(model_id, msgs):
        return "garbage" if model_id == "m1" else None

    res = simulate(cfg, MockProvider(script=script))
    assert res.status == "completed"
    assert all(f.model == "m0" for f in res.forecasts)
    bad = {f.agent_id for f in res.failures}
    assert bad == {Agent.make_id("m1", "stat"), Agent.make_id("m1", "contra")}
    assert len(res.failures) == 4  # 2 agents x 2 rounds, each after one retry


def test_budget_cap_aborts_and_keeps_partial_results():
    cfg = make_config(rounds=3, budget=0.0005)
    res = simulate(cfg)
    assert res.status == "aborted_budget"
    assert "budget cap" in res.error
    assert 0 < len(res.forecasts) < len(cfg.roster()) * 4


def test_zero_bankroll_agent_forecasts_but_never_trades():
    cfg = make_config(rounds=2)
    agents = make_agents(cfg)
    broke = Agent.make_id("m0", "contra")
    agents[broke] = agents[broke].model_copy(update={"bankroll": 0.0})
    res = simulate(cfg, agents=agents)
    assert any(f.agent_id == broke for f in res.forecasts)
    assert not any(t.agent_id == broke for t in res.trades)


def test_leakage_exclude_and_flag():
    # question resolved 2026-01-15: m0 (cutoff 2026-01-01) is clean, m1 (2026-02-01) leaks
    old_q = QUESTION.model_copy(update={"resolves_at": date(2026, 1, 15)})
    assert is_contaminated(old_q.resolves_at, date(2026, 2, 1))
    assert not is_contaminated(old_q.resolves_at, date(2026, 1, 1))

    res = simulate(make_config(policy="exclude"), question=old_q)
    assert set(res.excluded_agents) == {"m1::stat", "m1::contra"}
    assert all(f.model == "m0" for f in res.forecasts)

    res = simulate(make_config(policy="flag"), question=old_q)
    assert not res.excluded_agents
    assert all(f.leakage_flag == (f.model == "m1") for f in res.forecasts)


def test_all_agents_contaminated_raises():
    old_q = QUESTION.model_copy(update={"resolves_at": date(2025, 1, 1)})
    with pytest.raises(ValueError, match="no eligible agents"):
        simulate(make_config(), question=old_q)


def test_market_informed_mode_shows_prices_in_trading_rounds_only():
    from consensus_engine.llm.prompts import ExternalPrice

    cfg = make_config(rounds=1)
    mock = MockProvider()
    specs = build_agent_specs(cfg, make_agents(cfg))
    ext = [ExternalPrice("polymarket", 0.62, "liquidity $120,000")]
    res = asyncio.run(run_simulation(QUESTION, specs, mock, cfg.settings, external_prices=ext))
    assert res.mode == "market_informed"
    n = len(specs)
    for _, msgs in mock.calls[:n]:  # blind round
        assert "Polymarket" not in msgs[-1]["content"]
    for _, msgs in mock.calls[n:]:
        assert "- Polymarket: 0.620 (liquidity $120,000)" in msgs[-1]["content"]


def test_default_mode_is_independent_and_shows_no_external_prices():
    mock = MockProvider()
    res = simulate(make_config(rounds=1), mock)
    assert res.mode == "independent"
    assert not any("Public prediction market" in m[-1]["content"] for _, m in mock.calls)

import asyncio
import json
from datetime import date

import pytest

from consensus_engine.config import ModelConfig, Persona
from consensus_engine.llm import (
    BudgetExceeded,
    BudgetTracker,
    Completion,
    JudgmentParseError,
    MockProvider,
    parse_judgment,
    request_judgment,
)
from consensus_engine.llm.prompts import RoundContext, build_messages
from consensus_engine.models import Question

MODEL = ModelConfig(
    id="test/model",
    knowledge_cutoff=date(2026, 1, 1),
    input_usd_per_mtok=1.0,
    output_usd_per_mtok=1.0,
)
PERSONA = Persona(id="stat", name="Stat", instructions="Use base rates.")
QUESTION = Question(
    id="q1", text="Will X happen?", resolution_criteria="X happens", resolves_at="2026-12-31"
)
GOOD = '{"p": 0.62, "confidence": "medium", "rationale": "because"}'


def blind():
    return build_messages(QUESTION, PERSONA, RoundContext(0, 3, date(2026, 10, 13)))


def trading(price):
    ctx = RoundContext(1, 3, date(2026, 10, 13), price=price, price_path=[0.5], bankroll=900)
    return build_messages(QUESTION, PERSONA, ctx)


@pytest.mark.parametrize(
    "text",
    [
        GOOD,
        f"```json\n{GOOD}\n```",
        f"Sure! Here is my forecast:\n{GOOD}\nHope that helps.",
        '{"p": "0.62", "confidence": "Medium", "rationale": "because", "extra": 1}',
    ],
)
def test_parse_judgment_accepts(text):
    j = parse_judgment(text)
    assert j.p == pytest.approx(0.62)
    assert j.confidence == "medium"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "I think 60%",
        '{"p": 0.6, "confidence": "medium"',
        '{"p": 62, "confidence": "medium", "rationale": "x"}',
        '{"p": 0.6, "rationale": "x"}',
        "[0.6]",
    ],
)
def test_parse_judgment_rejects(text):
    with pytest.raises(JudgmentParseError):
        parse_judgment(text)


def test_prompts_blind_has_no_price_and_trading_does():
    blind_user = blind()[1]["content"]
    assert "Current market price" not in blind_user
    assert "bankroll" not in blind_user
    assert "blind round" in blind_user
    trade_user = trading(0.41)[1]["content"]
    assert "Current market price (YES): 0.410" in trade_user
    assert "900.0 credits" in trade_user
    assert PERSONA.instructions in blind()[0]["content"]


def test_mock_is_deterministic_and_parses():
    a = asyncio.run(MockProvider().complete(MODEL, blind(), max_tokens=100, temperature=0))
    b = asyncio.run(MockProvider().complete(MODEL, blind(), max_tokens=100, temperature=0))
    assert a == b
    assert 0 < parse_judgment(a.text).p < 1


def test_mock_varies_by_persona_and_moves_toward_price():
    other = Persona(id="c", name="C", instructions="Be contrarian.")
    m = MockProvider()
    p_stat = parse_judgment(
        asyncio.run(m.complete(MODEL, blind(), max_tokens=1, temperature=0)).text
    ).p
    msgs = build_messages(QUESTION, other, RoundContext(0, 3, date(2026, 10, 13)))
    p_other = parse_judgment(
        asyncio.run(m.complete(MODEL, msgs, max_tokens=1, temperature=0)).text
    ).p
    assert p_stat != p_other
    p_low = parse_judgment(
        asyncio.run(m.complete(MODEL, trading(0.01), max_tokens=1, temperature=0)).text
    ).p
    p_high = parse_judgment(
        asyncio.run(m.complete(MODEL, trading(0.99), max_tokens=1, temperature=0)).text
    ).p
    assert p_low < p_stat < p_high


def test_request_judgment_retries_once_then_succeeds():
    replies = iter(["not json at all", GOOD])
    mock = MockProvider(script=lambda model_id, msgs: next(replies))
    budget = BudgetTracker(10.0)
    j = asyncio.run(request_judgment(mock, MODEL, blind(), budget, max_tokens=100, temperature=0))
    assert j.p == pytest.approx(0.62)
    assert len(mock.calls) == 2
    retry_msgs = mock.calls[1][1]
    assert retry_msgs[-2] == {"role": "assistant", "content": "not json at all"}
    assert "could not be used" in retry_msgs[-1]["content"]
    assert budget.calls == 2


def test_request_judgment_gives_up_after_one_retry():
    mock = MockProvider(script=lambda model_id, msgs: "still not json")
    with pytest.raises(JudgmentParseError):
        asyncio.run(
            request_judgment(
                mock, MODEL, blind(), BudgetTracker(10.0), max_tokens=100, temperature=0
            )
        )
    assert len(mock.calls) == 2


def test_budget_tracker_caps_and_ignores_cached():
    budget = BudgetTracker(cap_usd=0.002)
    budget.charge(MODEL, Completion("x", 500, 500))  # $0.001
    budget.charge(MODEL, Completion("x", 10_000_000, 0, cached=True))  # free
    assert budget.spent_usd == pytest.approx(0.001)
    assert budget.cached_calls == 1
    with pytest.raises(BudgetExceeded):
        budget.charge(MODEL, Completion("x", 1000, 1000))
    with pytest.raises(BudgetExceeded):
        budget.check()


def test_request_judgment_refuses_when_budget_spent():
    budget = BudgetTracker(cap_usd=1e-9)
    budget.spent_usd = 1.0
    mock = MockProvider()
    with pytest.raises(BudgetExceeded):
        asyncio.run(request_judgment(mock, MODEL, blind(), budget, max_tokens=1, temperature=0))
    assert mock.calls == []


def test_mock_reply_is_strict_json():
    text = asyncio.run(MockProvider().complete(MODEL, blind(), max_tokens=1, temperature=0)).text
    assert set(json.loads(text)) == {"p", "confidence", "rationale"}

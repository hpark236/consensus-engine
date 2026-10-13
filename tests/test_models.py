from datetime import date

import pytest
from pydantic import ValidationError

from consensus_engine.models import P_MIN, Agent, LLMJudgment, Question, Side, Trade


def test_judgment_clips_extremes():
    assert LLMJudgment(p=0.0, confidence="low", rationale="x").p == P_MIN
    assert LLMJudgment(p=1.0, confidence="low", rationale="x").p == 1 - P_MIN
    assert LLMJudgment(p=0.42, confidence="HIGH ", rationale="x").confidence == "high"


@pytest.mark.parametrize("p", [-0.1, 1.5, 55])
def test_judgment_rejects_out_of_range(p):
    with pytest.raises(ValidationError):
        LLMJudgment(p=p, confidence="low", rationale="x")


def test_judgment_requires_fields():
    with pytest.raises(ValidationError):
        LLMJudgment.model_validate({"p": 0.5})
    with pytest.raises(ValidationError):
        LLMJudgment(p=0.5, confidence="certain", rationale="x")


def test_question_from_yaml(tmp_path):
    path = tmp_path / "q.yaml"
    path.write_text(
        "id: test-q\ntext: Will it rain?\nresolution_criteria: Rain gauge > 0\n"
        "resolves_at: 2026-12-01\n"
    )
    q = Question.from_yaml(path)
    assert q.resolves_at == date(2026, 12, 1)
    assert q.context == ""


def test_question_rejects_bad_id_and_unknown_fields():
    with pytest.raises(ValidationError):
        Question(id="Bad Id", text="t", resolution_criteria="c", resolves_at="2026-01-01")
    with pytest.raises(ValidationError):
        Question.model_validate(
            {
                "id": "ok",
                "text": "t",
                "resolution_criteria": "c",
                "resolves_at": "2026-01-01",
                "surprise": 1,
            }
        )


def test_agent_id():
    assert Agent.make_id("openai/gpt-x", "contrarian") == "openai/gpt-x::contrarian"


def test_trade_validates_prices():
    with pytest.raises(ValidationError):
        Trade(
            run_id="r",
            question_id="q",
            agent_id="a",
            round=1,
            side=Side.YES,
            shares=1,
            cost=0.5,
            price_before=0.5,
            price_after=1.0,
        )

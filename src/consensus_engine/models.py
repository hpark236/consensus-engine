"""Core domain models. Pure Pydantic; persistence tables live in `store.py`.

All amounts are simulated credits. Nothing here represents real money.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

# Probabilities from models are clipped into [P_MIN, 1 - P_MIN] so log loss stays finite
# and no agent can claim certainty.
P_MIN = 0.01


def utcnow() -> datetime:
    return datetime.now(UTC)


class Side(StrEnum):
    YES = "YES"
    NO = "NO"


class ExternalRef(BaseModel):
    """A confirmed link from a question to a public market on another venue (read-only data)."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["polymarket", "kalshi"]
    market_id: str = Field(min_length=1)
    note: str = ""


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    text: str = Field(min_length=1)
    resolution_criteria: str = Field(min_length=1)
    resolves_at: date
    context: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    # Links listed in the YAML count as confirmed: the author chose them by hand.
    external_refs: list[ExternalRef] = []

    @classmethod
    def from_yaml(cls, path: Path | str) -> Question:
        with Path(path).open() as f:
            return cls.model_validate(yaml.safe_load(f))


class Agent(BaseModel):
    """An agent is a (model, persona) pair with a persistent bankroll and reputation."""

    id: str
    model: str
    persona: str
    bankroll: float = Field(ge=0)
    reputation: float = Field(default=1.0, gt=0)

    @staticmethod
    def make_id(model: str, persona: str) -> str:
        return f"{model}::{persona}"


class LLMJudgment(BaseModel):
    """The only thing an LLM produces: a belief, a confidence level and a short rationale."""

    model_config = ConfigDict(extra="ignore")

    p: float
    confidence: Literal["low", "medium", "high"]
    rationale: str = Field(min_length=1, max_length=2000)

    @field_validator("p")
    @classmethod
    def _clip_p(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("p must be a probability between 0 and 1")
        return min(max(v, P_MIN), 1.0 - P_MIN)

    @field_validator("confidence", mode="before")
    @classmethod
    def _lower_confidence(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class Forecast(BaseModel):
    """One agent's belief in one round. Append-only once persisted."""

    run_id: str
    question_id: str
    agent_id: str
    model: str
    persona: str
    round: int = Field(ge=0)
    p: float = Field(gt=0, lt=1)
    confidence: Literal["low", "medium", "high"]
    rationale: str
    market_price_seen: float | None = None  # None in the blind round 0
    leakage_flag: bool = False
    reasoning: str | None = None  # the model's own reasoning text, when it returns one
    cost_usd: float = 0.0  # estimated spend for this judgment (0 when served from cache)
    created_at: datetime = Field(default_factory=utcnow)


class Trade(BaseModel):
    run_id: str
    question_id: str
    agent_id: str
    round: int = Field(ge=1)
    side: Side
    shares: float = Field(gt=0)
    cost: float = Field(gt=0)  # credits paid to the market maker
    price_before: float = Field(gt=0, lt=1)  # YES price before the trade
    price_after: float = Field(gt=0, lt=1)  # YES price after the trade
    # Inputs to the Kelly sizing, so every trade can be re-derived from the record.
    belief: float | None = None  # the agent's p this round
    bankroll_before: float | None = None
    full_kelly: float | None = None
    stake: float | None = None  # credits Kelly asked to commit before the belief cap
    capped_at_belief: bool | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Market(BaseModel):
    """LMSR market state: outstanding YES and NO shares and the liquidity parameter b."""

    question_id: str
    b: float = Field(gt=0)
    q_yes: float = 0.0
    q_no: float = 0.0


class Position(BaseModel):
    """An agent's holdings in one run's market. Each share settles to 1 credit if it wins."""

    agent_id: str
    yes_shares: float = 0.0
    no_shares: float = 0.0
    cost_paid: float = 0.0


class Resolution(BaseModel):
    question_id: str
    outcome: bool
    resolved_at: datetime = Field(default_factory=utcnow)
    note: str = ""

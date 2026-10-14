"""Provider interface, strict JSON judgment parsing with one retry, and the run budget."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

from pydantic import ValidationError

from consensus_engine.config import ModelConfig
from consensus_engine.models import LLMJudgment

Message = dict[str, str]

RETRY_PROMPT = (
    "Your previous reply could not be used: {error}. Reply again with ONLY the JSON object "
    '{{"p": <number between 0.01 and 0.99>, "confidence": "low" | "medium" | "high", '
    '"rationale": "<at most 80 words>"}} and nothing else.'
)


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    cached: bool = False
    # Reasoning text the model chose to return (OpenRouter `reasoning`), if any. Not every
    # model exposes it; some return only a summary and some return nothing.
    reasoning: str | None = None


class Provider(ABC):
    name: str = "provider"

    @abstractmethod
    async def complete(
        self,
        model: ModelConfig,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float,
    ) -> Completion: ...

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        pass


class ProviderError(RuntimeError):
    """A provider call failed after its own retries. Costs one agent one round, not the run."""


class JudgmentParseError(ValueError):
    pass


class BudgetExceeded(RuntimeError):
    pass


class BudgetTracker:
    """Hard per-run spending cap, estimated from token counts and configured prices."""

    def __init__(self, cap_usd: float) -> None:
        self.cap_usd = cap_usd
        self.spent_usd = 0.0
        self.calls = 0
        self.cached_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def check(self) -> None:
        if self.spent_usd >= self.cap_usd:
            raise BudgetExceeded(
                f"budget cap ${self.cap_usd:.2f} reached (spent ${self.spent_usd:.4f})"
            )

    def charge(self, model: ModelConfig, completion: Completion) -> float:
        self.calls += 1
        self.input_tokens += completion.input_tokens
        self.output_tokens += completion.output_tokens
        if completion.cached:
            self.cached_calls += 1
            return 0.0
        cost = model.cost_usd(completion.input_tokens, completion.output_tokens)
        self.spent_usd += cost
        if self.spent_usd > self.cap_usd:
            raise BudgetExceeded(
                f"budget cap ${self.cap_usd:.2f} exceeded (spent ${self.spent_usd:.4f})"
            )
        return cost


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json_object(text: str) -> dict:
    """Pull a single JSON object out of a model reply (tolerates code fences and stray prose)."""
    if not text or not text.strip():
        raise JudgmentParseError("empty reply")
    fenced = _FENCE.search(text)
    candidate = fenced.group(1) if fenced else text
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        raise JudgmentParseError("no JSON object found")
    try:
        obj = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError as e:
        raise JudgmentParseError(f"invalid JSON ({e.msg})") from e
    if not isinstance(obj, dict):
        raise JudgmentParseError("JSON is not an object")
    return obj


def parse_judgment(text: str) -> LLMJudgment:
    obj = extract_json_object(text)
    try:
        return LLMJudgment.model_validate(obj)
    except ValidationError as e:
        problems = "; ".join(
            f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()
        )
        raise JudgmentParseError(f"JSON failed validation ({problems})") from e


@dataclass(frozen=True)
class Judged:
    """A parsed judgment plus what it took to get it (for the audit trail and the UI)."""

    judgment: LLMJudgment
    reasoning: str | None
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cached: bool
    attempts: int


async def request_judgment_detailed(
    provider: Provider,
    model: ModelConfig,
    messages: list[Message],
    budget: BudgetTracker,
    *,
    max_tokens: int,
    temperature: float,
) -> Judged:
    """Ask for a judgment; on malformed output retry exactly once with the parse error shown.

    Raises JudgmentParseError if the retry is also unusable, BudgetExceeded if the cap is hit.
    """
    budget.check()
    first = await provider.complete(model, messages, max_tokens=max_tokens, temperature=temperature)
    cost = budget.charge(model, first)
    try:
        return _judged(parse_judgment(first.text), [first], cost)
    except JudgmentParseError as error:
        retry_messages = [
            *messages,
            {"role": "assistant", "content": first.text},
            {"role": "user", "content": RETRY_PROMPT.format(error=error)},
        ]
    budget.check()
    second = await provider.complete(
        model, retry_messages, max_tokens=max_tokens, temperature=temperature
    )
    cost += budget.charge(model, second)
    return _judged(parse_judgment(second.text), [first, second], cost)


def _judged(judgment: LLMJudgment, calls: list[Completion], cost: float) -> Judged:
    reasoning = "\n\n".join(c.reasoning for c in calls if c.reasoning) or None
    return Judged(
        judgment=judgment,
        reasoning=reasoning,
        cost_usd=cost,
        input_tokens=sum(c.input_tokens for c in calls),
        output_tokens=sum(c.output_tokens for c in calls),
        cached=all(c.cached for c in calls),
        attempts=len(calls),
    )


async def request_judgment(
    provider: Provider,
    model: ModelConfig,
    messages: list[Message],
    budget: BudgetTracker,
    *,
    max_tokens: int,
    temperature: float,
) -> LLMJudgment:
    judged = await request_judgment_detailed(
        provider, model, messages, budget, max_tokens=max_tokens, temperature=temperature
    )
    return judged.judgment

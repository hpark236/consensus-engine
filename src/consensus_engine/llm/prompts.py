"""Prompt construction. The LLM is asked for judgment only; it never sizes trades."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from consensus_engine.config import Persona
from consensus_engine.llm.base import Message
from consensus_engine.models import Question

OUTPUT_RULES = """\
You are one forecaster among many in a simulated forecasting exercise that uses play credits \
only. Your job is to give your honest probability that the question below resolves YES, \
judged strictly by its resolution criteria.

Reply with ONLY a JSON object, no markdown and no other text:
{"p": <number between 0.01 and 0.99>, "confidence": "low" | "medium" | "high", \
"rationale": "<at most 80 words>"}"""

BLIND_ROUND = (
    "This is the blind round. You have not seen any market price or any other forecaster's "
    "view. Form your own independent estimate."
)

TRADING_ROUND = """\
Trading round {round} of {total_rounds}.
Current market price (YES): {price:.3f}
Recent price path (oldest to newest): {path}
Your simulated bankroll: {bankroll:.1f} credits
Your previous forecast: {previous}

The market price aggregates the other forecasters' trades. Give your own probability; \
the engine sizes your trade from the gap between your probability and the price."""


EXTERNAL_PRICES = """\
Public prediction market prices for this or a closely related question (their resolution \
criteria may differ from ours; treat them as evidence, not as the answer):
{lines}"""


@dataclass(frozen=True)
class ExternalPrice:
    """A public venue price shown to agents in market-informed mode only."""

    source: str
    probability: float
    depth: str  # human-readable liquidity, e.g. "liquidity $152,987"


@dataclass(frozen=True)
class RoundContext:
    round: int
    total_rounds: int
    today: date
    price: float | None = None
    price_path: list[float] = field(default_factory=list)
    bankroll: float | None = None
    previous_p: float | None = None
    external: tuple[ExternalPrice, ...] = ()

    @property
    def blind(self) -> bool:
        return self.round == 0


def build_messages(question: Question, persona: Persona, ctx: RoundContext) -> list[Message]:
    system = f"{persona.instructions.strip()}\n\n{OUTPUT_RULES}"
    parts = [
        f"Today's date: {ctx.today.isoformat()}",
        f"Question: {question.text}",
        f"Resolution criteria: {question.resolution_criteria}",
        f"Resolves on: {question.resolves_at.isoformat()}",
        f"Context:\n{question.context.strip() or 'No additional context provided.'}",
        "",
    ]
    if ctx.blind:
        parts.append(BLIND_ROUND)
    else:
        if ctx.price is None or ctx.bankroll is None:
            raise ValueError("trading rounds need a price and a bankroll")
        parts.append(
            TRADING_ROUND.format(
                round=ctx.round,
                total_rounds=ctx.total_rounds,
                price=ctx.price,
                path=", ".join(f"{x:.3f}" for x in ctx.price_path) or "none yet",
                bankroll=ctx.bankroll,
                previous="none" if ctx.previous_p is None else f"{ctx.previous_p:.3f}",
            )
        )
        if ctx.external:
            lines = "\n".join(
                f"- {e.source.capitalize()}: {e.probability:.3f} ({e.depth})" for e in ctx.external
            )
            parts += ["", EXTERNAL_PRICES.format(lines=lines)]
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(parts)},
    ]

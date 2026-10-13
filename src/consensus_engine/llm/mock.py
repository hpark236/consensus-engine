"""Deterministic offline provider for tests and dry runs. Spends nothing, needs no network.

Each (model, persona, question) gets a stable base belief derived from a hash. In trading
rounds the mock reads the market price from the prompt and moves 30% of the way toward it,
which is enough to exercise the market dynamics without any real reasoning.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable

from consensus_engine.config import ModelConfig
from consensus_engine.llm.base import Completion, Message, Provider

_QUESTION = re.compile(r"^Question: (.*)$", re.MULTILINE)
_PRICE = re.compile(r"^Current market price \(YES\): ([0-9.]+)$", re.MULTILINE)

Script = Callable[[str, list[Message]], str | None]


def _unit(*parts: str) -> float:
    digest = hashlib.sha256("\x1f".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


class MockProvider(Provider):
    name = "mock"

    def __init__(self, script: Script | None = None, price_pull: float = 0.3) -> None:
        """`script(model_id, messages)` may return a raw reply to override the default."""
        self.script = script
        self.price_pull = price_pull
        self.calls: list[tuple[str, list[Message]]] = []

    async def complete(
        self,
        model: ModelConfig,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float,
    ) -> Completion:
        self.calls.append((model.id, messages))
        text = self.script(model.id, messages) if self.script else None
        if text is None:
            text = self._default_reply(model.id, messages)
        prompt_chars = sum(len(m["content"]) for m in messages)
        return Completion(text=text, input_tokens=prompt_chars // 4, output_tokens=len(text) // 4)

    def _default_reply(self, model_id: str, messages: list[Message]) -> str:
        system = messages[0]["content"]
        user = next(m["content"] for m in messages if m["role"] == "user")
        q = _QUESTION.search(user)
        question = q.group(1) if q else user
        base = 0.15 + 0.7 * _unit(model_id, system, question)
        price = _PRICE.search(user)
        p = (
            base
            if price is None
            else (1 - self.price_pull) * base + self.price_pull * float(price.group(1))
        )
        confidence = ("low", "medium", "high")[int(_unit("conf", model_id, system, question) * 3)]
        return json.dumps(
            {
                "p": round(p, 4),
                "confidence": confidence,
                "rationale": f"Mock forecast from {model_id}; deterministic, not real reasoning.",
            }
        )

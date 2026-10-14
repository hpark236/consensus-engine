"""SQLite cache of raw LLM replies keyed by (model, prompt hash), for reproducible reruns."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from consensus_engine.config import ModelConfig
from consensus_engine.llm.base import Completion, Message, Provider


def prompt_hash(
    messages: list[Message], max_tokens: int, temperature: float, extra: str = ""
) -> str:
    canonical = json.dumps(
        {"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "x": extra},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class ResponseCache:
    def __init__(self, path: Path | str) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS llm_cache ("
            " model TEXT NOT NULL, prompt_hash TEXT NOT NULL, text TEXT NOT NULL,"
            " input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,"
            " created_at TEXT NOT NULL, PRIMARY KEY (model, prompt_hash))"
        )
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(llm_cache)")}
        if "reasoning" not in cols:
            self._db.execute("ALTER TABLE llm_cache ADD COLUMN reasoning TEXT")
        self._db.commit()

    def get(self, model: str, key: str) -> Completion | None:
        row = self._db.execute(
            "SELECT text, input_tokens, output_tokens, reasoning FROM llm_cache"
            " WHERE model = ? AND prompt_hash = ?",
            (model, key),
        ).fetchone()
        if row is None:
            return None
        return Completion(
            text=row[0], input_tokens=row[1], output_tokens=row[2], cached=True, reasoning=row[3]
        )

    def put(self, model: str, key: str, completion: Completion) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO llm_cache"
            " (model, prompt_hash, text, input_tokens, output_tokens, created_at, reasoning)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                model,
                key,
                completion.text,
                completion.input_tokens,
                completion.output_tokens,
                datetime.now(UTC).isoformat(),
                completion.reasoning,
            ),
        )
        self._db.commit()

    def close(self) -> None:
        self._db.close()


class CachedProvider(Provider):
    """Wraps any provider; cache hits are returned with cached=True and cost nothing."""

    def __init__(self, inner: Provider, cache: ResponseCache) -> None:
        self.inner = inner
        self.cache = cache
        self.name = inner.name

    async def complete(
        self,
        model: ModelConfig,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float,
    ) -> Completion:
        key = prompt_hash(messages, max_tokens, temperature, extra=model.reasoning_effort or "")
        hit = self.cache.get(model.id, key)
        if hit is not None:
            return hit
        completion = await self.inner.complete(
            model, messages, max_tokens=max_tokens, temperature=temperature
        )
        self.cache.put(model.id, key, completion)
        return completion

    async def aclose(self) -> None:
        await self.inner.aclose()
        self.cache.close()

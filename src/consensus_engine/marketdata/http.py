"""GET-only HTTP client for public market data: rate limit, retries with backoff, TTL cache.

There is deliberately no method for POST/PUT/DELETE and no way to attach credentials.
"""

from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
USER_AGENT = "consensus-engine/0.1 (read-only research)"


class MarketDataError(RuntimeError):
    pass


class NotFound(MarketDataError):
    pass


class RateLimiter:
    """Spaces requests at least 1/rps seconds apart."""

    def __init__(
        self,
        rps: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.interval = 1.0 / rps
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = self._clock()
            wait = self._next - now
            if wait > 0:
                await self._sleep(wait)
            self._next = max(now, self._next) + self.interval


class HTTPCache:
    """SQLite cache of JSON bodies keyed by URL + params, read back within a max age."""

    def __init__(self, path: Path | str = ":memory:", clock: Callable[[], float] = time.time):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS http_cache"
            " (key TEXT PRIMARY KEY, body TEXT NOT NULL, fetched_at REAL NOT NULL)"
        )
        self._clock = clock

    @staticmethod
    def key(url: str, params: dict | None) -> str:
        return url + "?" + json.dumps(params or {}, sort_keys=True)

    def get(self, key: str, max_age_s: float) -> Any | None:
        row = self._db.execute(
            "SELECT body, fetched_at FROM http_cache WHERE key = ?", (key,)
        ).fetchone()
        if row is None or self._clock() - row[1] > max_age_s:
            return None
        return json.loads(row[0])

    def put(self, key: str, body: Any) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO http_cache VALUES (?, ?, ?)",
            (key, json.dumps(body), self._clock()),
        )
        self._db.commit()

    def close(self) -> None:
        self._db.close()


class ReadOnlyHTTP:
    def __init__(
        self,
        base_url: str,
        *,
        rps: float = 5.0,
        max_retries: int = 3,
        backoff_base_s: float = 0.5,
        timeout_s: float = 20.0,
        cache: HTTPCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=httpx.Timeout(timeout_s),
            transport=transport,
        )
        self._limiter = RateLimiter(rps, sleep=sleep)
        self._cache = cache
        self._max_retries = max_retries
        self._backoff = backoff_base_s
        self._sleep = sleep

    async def get_json(self, path: str, params: dict | None = None, *, ttl_s: float = 0) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        key = HTTPCache.key(self.base_url + path, params)
        if self._cache is not None and ttl_s > 0:
            hit = self._cache.get(key, ttl_s)
            if hit is not None:
                return hit
        body = await self._fetch(path, params)
        if self._cache is not None and ttl_s > 0:
            self._cache.put(key, body)
        return body

    async def _fetch(self, path: str, params: dict) -> Any:
        last_error = "unknown error"
        for attempt in range(self._max_retries + 1):
            retry_after = None
            await self._limiter.acquire()
            try:
                resp = await self._client.get(path, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_error = f"{type(e).__name__}: {e}"
            else:
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 404:
                    raise NotFound(f"{self.base_url}{path} not found")
                if resp.status_code not in RETRYABLE_STATUS:
                    raise MarketDataError(
                        f"HTTP {resp.status_code} from {self.base_url}{path}: {resp.text[:300]}"
                    )
                last_error = f"HTTP {resp.status_code}"
                header = resp.headers.get("retry-after")
                try:
                    retry_after = float(header) if header is not None else None
                except ValueError:
                    retry_after = None
            if attempt < self._max_retries:
                delay = retry_after
                if delay is None:
                    delay = self._backoff * 2**attempt + random.uniform(0, self._backoff)
                await self._sleep(delay)
        raise MarketDataError(f"giving up on {self.base_url}{path}: {last_error}")

    async def aclose(self) -> None:
        await self._client.aclose()

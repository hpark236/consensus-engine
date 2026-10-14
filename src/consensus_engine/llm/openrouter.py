"""OpenRouter chat-completions provider: one API key, many model families."""

from __future__ import annotations

import asyncio
import os
import random
from collections.abc import Awaitable, Callable

import httpx

from consensus_engine.config import ModelConfig
from consensus_engine.llm.base import Completion, Message, Provider, ProviderError

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}
API_KEY_ENV = "OPENROUTER_API_KEY"


class OpenRouterError(ProviderError):
    pass


class OpenRouterProvider(Provider):
    name = "openrouter"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        concurrency: int = 8,
        timeout_s: float = 90.0,
        max_retries: int = 3,
        backoff_base_s: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not api_key:
            raise ValueError(f"missing OpenRouter API key (set {API_KEY_ENV} in .env)")
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "X-Title": "consensus-engine",
            },
            timeout=httpx.Timeout(timeout_s),
            transport=transport,
        )
        self._semaphore = asyncio.Semaphore(concurrency)
        self._max_retries = max_retries
        self._backoff_base_s = backoff_base_s
        self._sleep = sleep

    @classmethod
    def from_env(cls, **kwargs) -> OpenRouterProvider:
        return cls(os.environ.get(API_KEY_ENV, ""), **kwargs)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def complete(
        self,
        model: ModelConfig,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float,
    ) -> Completion:
        payload: dict = {
            "model": model.id,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if model.reasoning_effort:
            # Keep the reasoning in the reply so the UI can show each agent's thought process.
            # It is billed as output tokens either way.
            payload["reasoning"] = {"effort": model.reasoning_effort, "exclude": False}
        async with self._semaphore:
            data = await self._post(payload)
        return _to_completion(data, messages)

    async def _post(self, payload: dict) -> dict:
        last_error = "unknown error"
        for attempt in range(self._max_retries + 1):
            retry_after: float | None = None
            try:
                resp = await self._client.post("/chat/completions", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_error = f"{type(e).__name__}: {e}"
            else:
                if resp.status_code == 200:
                    data = resp.json()
                    err = data.get("error")
                    if not err:
                        return data
                    code = err.get("code") if isinstance(err, dict) else None
                    last_error = f"OpenRouter error {code}: {_err_message(err)}"
                    if code not in RETRYABLE_STATUS:
                        raise OpenRouterError(last_error)
                elif resp.status_code in RETRYABLE_STATUS:
                    last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                    retry_after = _retry_after(resp)
                else:
                    raise OpenRouterError(
                        f"HTTP {resp.status_code} for model {payload['model']}: {resp.text[:500]}"
                    )
            if attempt < self._max_retries:
                delay = retry_after
                if delay is None:
                    delay = self._backoff_base_s * 2**attempt
                    delay += random.uniform(0, self._backoff_base_s)
                await self._sleep(delay)
        raise OpenRouterError(
            f"giving up on {payload['model']} after {self._max_retries + 1} attempts: {last_error}"
        )


def _err_message(err: object) -> str:
    return str(err.get("message", err)) if isinstance(err, dict) else str(err)


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("retry-after")
    try:
        return max(float(value), 0.0) if value is not None else None
    except ValueError:
        return None


def _to_completion(data: dict, messages: list[Message]) -> Completion:
    try:
        message = data["choices"][0]["message"]
        content = message.get("content")
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise OpenRouterError(f"unexpected response shape: {str(data)[:300]}") from e
    if isinstance(content, list):  # some providers return content parts
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    text = content or ""
    usage = data.get("usage") or {}
    input_tokens = usage.get("prompt_tokens")
    output_tokens = usage.get("completion_tokens")
    if input_tokens is None:
        input_tokens = sum(len(m["content"]) for m in messages) // 4
    if output_tokens is None:
        output_tokens = len(text) // 4
    return Completion(
        text=text,
        input_tokens=int(input_tokens),
        output_tokens=int(output_tokens),
        reasoning=_reasoning(message),
    )


def _reasoning(message: dict) -> str | None:
    """Readable reasoning from a reply: plain `reasoning`, else text/summary details.

    Encrypted reasoning details carry nothing readable and are ignored.
    """
    plain = message.get("reasoning")
    if isinstance(plain, str) and plain.strip():
        return plain.strip()
    parts = []
    for d in message.get("reasoning_details") or []:
        if not isinstance(d, dict):
            continue
        text = d.get("text") if d.get("type") == "reasoning.text" else None
        if d.get("type") == "reasoning.summary":
            text = d.get("summary")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n\n".join(parts) or None

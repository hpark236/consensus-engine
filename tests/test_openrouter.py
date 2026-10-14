"""OpenRouter provider tests. All HTTP goes through httpx.MockTransport; no network."""

import asyncio
import json
from datetime import date

import httpx
import pytest

from consensus_engine.config import ModelConfig
from consensus_engine.llm import MockProvider
from consensus_engine.llm.cache import CachedProvider, ResponseCache
from consensus_engine.llm.openrouter import OpenRouterError, OpenRouterProvider

MODEL = ModelConfig(
    id="vendor/model-x",
    knowledge_cutoff=date(2026, 1, 1),
    input_usd_per_mtok=1.0,
    output_usd_per_mtok=2.0,
    reasoning_effort="low",
)
MSGS = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hello"}]
REPLY = '{"p": 0.3, "confidence": "low", "rationale": "r"}'


def ok_body(text=REPLY, usage=True):
    body = {"choices": [{"message": {"role": "assistant", "content": text}}]}
    if usage:
        body["usage"] = {"prompt_tokens": 120, "completion_tokens": 40}
    return body


def make_provider(handler, **kw):
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    provider = OpenRouterProvider(
        "sk-test", transport=httpx.MockTransport(handler), sleep=fake_sleep, **kw
    )
    return provider, sleeps


def run(provider, model=MODEL, msgs=MSGS):
    async def go():
        try:
            return await provider.complete(model, msgs, max_tokens=500, temperature=0.4)
        finally:
            await provider.aclose()

    return asyncio.run(go())


def test_success_sends_expected_request():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    provider, _ = make_provider(handler)
    c = run(provider)
    assert c.text == REPLY and c.input_tokens == 120 and c.output_tokens == 40
    assert not c.cached
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["model"] == "vendor/model-x"
    assert seen["body"]["max_tokens"] == 500
    assert seen["body"]["reasoning"] == {"effort": "low", "exclude": False}


def test_retries_on_429_and_honours_retry_after():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, text="slow down")
        if len(calls) == 2:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json=ok_body())

    provider, sleeps = make_provider(handler, backoff_base_s=0.5)
    assert run(provider).text == REPLY
    assert len(calls) == 3
    assert sleeps[0] == 7.0
    assert 1.0 <= sleeps[1] <= 1.5  # 0.5 * 2**1 + jitter in [0, 0.5]


def test_retries_on_timeout_then_gives_up():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    provider, sleeps = make_provider(handler, max_retries=2)
    with pytest.raises(OpenRouterError, match="after 3 attempts"):
        run(provider)
    assert len(sleeps) == 2


def test_non_retryable_status_fails_fast():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(401, text="bad key")

    provider, _ = make_provider(handler)
    with pytest.raises(OpenRouterError, match="HTTP 401"):
        run(provider)
    assert len(calls) == 1


def test_error_in_200_body():
    def handler(request):
        return httpx.Response(200, json={"error": {"code": 400, "message": "no such model"}})

    provider, _ = make_provider(handler)
    with pytest.raises(OpenRouterError, match="no such model"):
        run(provider)


def test_missing_usage_and_empty_content():
    def handler(request):
        return httpx.Response(200, json=ok_body(text=None, usage=False))

    provider, _ = make_provider(handler)
    c = run(provider)
    assert c.text == ""
    assert c.input_tokens > 0 and c.output_tokens == 0


def test_concurrency_limit():
    in_flight = {"now": 0, "max": 0}

    async def handler(request):
        in_flight["now"] += 1
        in_flight["max"] = max(in_flight["max"], in_flight["now"])
        await asyncio.sleep(0.01)
        in_flight["now"] -= 1
        return httpx.Response(200, json=ok_body())

    provider, _ = make_provider(handler, concurrency=2)

    async def go():
        await asyncio.gather(
            *[provider.complete(MODEL, MSGS, max_tokens=10, temperature=0) for _ in range(8)]
        )
        await provider.aclose()

    asyncio.run(go())
    assert in_flight["max"] == 2


def test_from_env_requires_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        OpenRouterProvider.from_env()


def test_cache_hits_skip_inner_provider(tmp_path):
    inner = MockProvider()
    cache_path = tmp_path / "cache.sqlite"
    provider = CachedProvider(inner, ResponseCache(cache_path))

    async def go(p, msgs):
        return await p.complete(MODEL, msgs, max_tokens=10, temperature=0.5)

    first = asyncio.run(go(provider, MSGS))
    second = asyncio.run(go(provider, MSGS))
    assert not first.cached and second.cached
    assert second.text == first.text
    assert len(inner.calls) == 1
    other = [*MSGS[:1], {"role": "user", "content": "different"}]
    assert not asyncio.run(go(provider, other)).cached
    assert len(inner.calls) == 2

    # persists across instances
    reopened = CachedProvider(MockProvider(), ResponseCache(cache_path))
    assert asyncio.run(go(reopened, MSGS)).cached


@pytest.mark.parametrize(
    "message,expected",
    [
        ({"content": REPLY, "reasoning": "  weighing base rates  "}, "weighing base rates"),
        (
            {
                "content": REPLY,
                "reasoning_details": [
                    {"type": "reasoning.summary", "summary": "summary one"},
                    {"type": "reasoning.encrypted", "data": "opaque"},
                    {"type": "reasoning.text", "text": "step two"},
                ],
            },
            "summary one\n\nstep two",
        ),
        ({"content": REPLY, "reasoning_details": [{"type": "reasoning.encrypted"}]}, None),
        ({"content": REPLY}, None),
    ],
)
def test_reasoning_is_captured_when_returned(message, expected):
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": message}]})

    provider, _ = make_provider(handler)
    assert run(provider).reasoning == expected


def test_cache_keeps_reasoning(tmp_path):
    from consensus_engine.llm.base import Completion

    cache = ResponseCache(tmp_path / "c.sqlite")
    cache.put("m", "k", Completion("t", 1, 2, reasoning="why"))
    hit = cache.get("m", "k")
    assert hit.cached and hit.reasoning == "why"

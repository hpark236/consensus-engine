import asyncio

import httpx
import pytest

from consensus_engine.marketdata.base import match_score, parse_time, query_tokens, to_float
from consensus_engine.marketdata.http import (
    HTTPCache,
    MarketDataError,
    NotFound,
    RateLimiter,
    ReadOnlyHTTP,
)
from consensus_engine.marketdata.models import top_of_book

from .marketdata_helpers import FixtureTransport, no_sleep


def make_client(handler, **kw):
    transport = (
        handler if isinstance(handler, httpx.MockTransport) else httpx.MockTransport(handler)
    )
    return ReadOnlyHTTP("https://api.example.com/v1", transport=transport, sleep=no_sleep, **kw)


def run(coro):
    return asyncio.run(coro)


def test_get_json_retries_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(503 if len(calls) == 1 else 429, headers={"retry-after": "1"})
        return httpx.Response(200, json={"ok": True})

    client = make_client(handler)
    assert run(client.get_json("/x")) == {"ok": True}
    assert len(calls) == 3


def test_not_found_and_hard_errors_fail_fast():
    client = make_client(lambda r: httpx.Response(404))
    with pytest.raises(NotFound):
        run(client.get_json("/missing"))
    calls = []

    def bad(request):
        calls.append(1)
        return httpx.Response(400, text="bad")

    with pytest.raises(MarketDataError, match="HTTP 400"):
        run(make_client(bad).get_json("/x"))
    assert len(calls) == 1


def test_gives_up_after_retries():
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    with pytest.raises(MarketDataError, match="giving up"):
        run(make_client(handler, max_retries=2).get_json("/x"))


def test_cache_respects_ttl():
    clock = {"t": 1000.0}
    cache = HTTPCache(clock=lambda: clock["t"])
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"n": len(calls)})

    client = make_client(handler, cache=cache)
    assert run(client.get_json("/x", {"a": 1}, ttl_s=60)) == {"n": 1}
    assert run(client.get_json("/x", {"a": 1}, ttl_s=60)) == {"n": 1}
    assert run(client.get_json("/x", {"a": 2}, ttl_s=60)) == {"n": 2}
    clock["t"] += 61
    assert run(client.get_json("/x", {"a": 1}, ttl_s=60)) == {"n": 3}
    assert run(client.get_json("/x", {"a": 1})) == {"n": 4}  # ttl 0 never caches


def test_requests_are_get_without_credentials():
    transport = FixtureTransport({"/v1/x": {"ok": 1}})
    run(make_client(transport).get_json("/x", {"q": "a", "skip": None}))
    (req,) = transport.requests
    assert req.method == "GET" and "skip" not in req.url.params
    assert not hasattr(ReadOnlyHTTP, "post")


def test_rate_limiter_spaces_requests():
    now = {"t": 0.0}
    slept = []

    async def fake_sleep(s):
        slept.append(s)
        now["t"] += s

    limiter = RateLimiter(rps=4, clock=lambda: now["t"], sleep=fake_sleep)

    async def go():
        for _ in range(3):
            await limiter.acquire()

    run(go())
    assert slept == [pytest.approx(0.25), pytest.approx(0.25)]


def test_helpers():
    assert top_of_book(0.4, 0.5) == (0.4, 0.5, pytest.approx(0.45), pytest.approx(0.1))
    assert top_of_book(0.0, 1.0, 0.3) == (None, None, 0.3, None)
    assert top_of_book(None, 0.6) == (None, 0.6, None, None)
    assert query_tokens("Will Palantir beat EPS?") == {"palantir", "beat", "eps"}
    assert match_score("palantir earnings", "Palantir earnings mention") == 2
    assert parse_time("2026-11-16T15:00:00Z").tzinfo is not None
    assert parse_time("garbage") is None
    assert to_float("0.79") == 0.79 and to_float("") is None

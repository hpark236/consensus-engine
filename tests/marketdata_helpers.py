"""Serve recorded fixtures through httpx.MockTransport and enforce read-only requests."""

import json
from pathlib import Path

import httpx

FIXTURES = Path(__file__).parent / "fixtures"


def load(rel: str):
    return json.loads((FIXTURES / rel).read_text())


class FixtureTransport(httpx.MockTransport):
    """routes: {path or (path, frozenset(param items)) -> fixture name | dict | callable}."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.requests: list[httpx.Request] = []
        super().__init__(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET", "market data clients must be read-only"
        assert "authorization" not in request.headers, "no credentials may be sent"
        self.requests.append(request)
        path = request.url.path
        for key in (path, (path, frozenset(request.url.params.items()))):
            if key in self.routes:
                target = self.routes[key]
                break
        else:
            matches = [
                v
                for k, v in self.routes.items()
                if isinstance(k, tuple)
                and k[0] == path
                and k[1] <= frozenset(request.url.params.items())
            ]
            if not matches:
                return httpx.Response(404, json={"error": "not found"})
            target = matches[0]
        if callable(target):
            return target(request)
        body = load(target) if isinstance(target, str) else target
        return httpx.Response(200, json=body)


async def no_sleep(_s: float) -> None:
    return None

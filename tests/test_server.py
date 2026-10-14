"""Engine server tests. The provider is a test double; no network, no API key."""

import asyncio
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from consensus_engine.llm import MockProvider
from consensus_engine.server import create_app
from tests.conftest import REPO_ROOT

QUESTIONS = REPO_ROOT / "questions"
PLTR = "pltr-q3-2026-eps-beat"


class Double(MockProvider):
    """Stands in for OpenRouter in tests. Named so the live-data guard accepts its runs."""

    name = "test-double"

    def __init__(self, delay=0.0):
        super().__init__()
        self.delay = delay

    async def complete(self, *a, **kw):
        if self.delay:
            await asyncio.sleep(self.delay)
        return await super().complete(*a, **kw)


class Factory:
    name = "test-double"

    def __init__(self, problem=None, delay=0.0):
        self._problem = problem
        self.delay = delay

    def problem(self):
        return self._problem

    def create(self, concurrency):
        return Double(self.delay)


def no_sources(settings, names):
    return {}


_open: list[TestClient] = []


@pytest.fixture(autouse=True)
def _close_clients():
    yield
    while _open:
        _open.pop().__exit__(None, None, None)


def make_client(tmp_path, config_dir, **kw):
    """A client that keeps one event loop alive, so background runs keep going."""
    kw.setdefault("providers", Factory())
    app = create_app(
        db_path=tmp_path / "live.sqlite",
        config_dir=config_dir,
        questions_dir=QUESTIONS,
        sources=no_sources,
        **kw,
    )
    client = TestClient(app)
    client.__enter__()
    _open.append(client)
    return client


def read_events(client, run_id, headers=None):
    out = []
    with client.stream("GET", f"/api/runs/{run_id}/events", headers=headers or {}) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line.strip():
                out.append(json.loads(line))
    return out


def test_health_and_auth(tmp_path, config_dir):
    c = make_client(tmp_path, config_dir, password="s3cret")
    h = c.get("/api/health").json()
    assert h["auth_required"] is True and h["provider_problem"] is None
    assert c.get("/api/state").status_code == 401
    assert c.get("/api/state", headers={"Authorization": "Bearer nope"}).status_code == 401
    ok = c.get("/api/state", headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 200
    data = ok.json()
    # question files are registered so the terminal can launch them
    assert {q["id"] for q in data["questions"]} >= {PLTR, "fed-oct-2026-hold"}
    assert data["provenance"] == "empty" and data["engine"]["active_run"] is None
    assert c.post("/api/runs", json={"question_id": PLTR}).status_code == 401


def test_launch_streams_events_and_saves_run(tmp_path, config_dir):
    c = make_client(tmp_path, config_dir)
    roster = c.get("/api/state").json()["engine"]["roster"]
    r = c.post("/api/runs", json={"question_id": PLTR, "rounds": 1, "agent_ids": roster[:4]})
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    events = read_events(c, run_id)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "run_started" and kinds[-1] == "run_finished"
    assert [e["seq"] for e in events] == list(range(len(events)))
    assert events[-1]["status"] == "completed"
    # a finished run's log can be replayed, or resumed from a sequence number
    assert read_events(c, run_id) == events
    tail = c.get(f"/api/runs/{run_id}/events?after=3")
    assert [json.loads(x)["seq"] for x in tail.text.splitlines() if x][0] == 3

    state = c.get("/api/state").json()
    run = state["runs"][run_id]
    assert run["provider"] == "test-double" and run["n_agents"] == 4
    assert state["provenance"] == "live"
    assert any(f["cost_usd"] > 0 for f in run["forecasts"])
    # second run needs explicit rerun
    again = c.post("/api/runs", json={"question_id": PLTR, "rounds": 1})
    assert again.status_code == 400 and "already has a run" in again.json()["detail"]


def test_one_run_at_a_time_and_stop(tmp_path, config_dir):
    c = make_client(tmp_path, config_dir, providers=Factory(delay=0.05))
    run_id = c.post("/api/runs", json={"question_id": PLTR, "rounds": 3}).json()["run_id"]
    busy = c.post("/api/runs", json={"question_id": "fed-oct-2026-hold"})
    assert busy.status_code == 409
    assert c.get("/api/live").json()["run_id"] == run_id
    assert c.post(f"/api/runs/{run_id}/stop").status_code == 200
    events = read_events(c, run_id)
    assert events[-1]["type"] == "run_finished" and events[-1]["status"] == "aborted_user"
    assert c.get("/api/health").json()["active_run"] is None
    run = c.get("/api/state").json()["runs"][run_id]
    assert run["status"] == "aborted_user"


def test_launch_refusals(tmp_path, config_dir):
    c = make_client(tmp_path, config_dir, providers=Factory(problem="OPENROUTER_API_KEY unset"))
    r = c.post("/api/runs", json={"question_id": PLTR})
    assert r.status_code == 503 and "OPENROUTER_API_KEY" in r.json()["detail"]

    c = make_client(tmp_path / "b", config_dir, daily_budget_usd=0.0)
    assert c.post("/api/runs", json={"question_id": PLTR}).status_code == 429

    c = make_client(tmp_path / "c", config_dir)
    assert c.post("/api/runs", json={"question_id": "nope"}).status_code == 404
    bad = c.post("/api/runs", json={"question_id": PLTR, "rounds": 99})
    assert bad.status_code == 400 and "rounds" in bad.json()["detail"]
    mi = c.post("/api/runs", json={"question_id": PLTR, "market_informed": True})
    assert mi.status_code == 400 and "linked market" in mi.json()["detail"]


def test_refuses_database_with_mock_runs(tmp_path, config_dir):
    from consensus_engine.config import load_config
    from consensus_engine.models import Question
    from consensus_engine.runner import execute_run, prepare_run
    from consensus_engine.store import Store

    store = Store(tmp_path / "live.sqlite")
    cfg = load_config(config_dir)
    q = Question.from_yaml(QUESTIONS / "pltr_q3_2026_eps_beat.yaml")
    prepared = prepare_run(store, cfg, q)
    prepared.specs = prepared.specs[:2]
    asyncio.run(execute_run(store, prepared, MockProvider(), {}))
    with pytest.raises(RuntimeError, match="mock-provider runs"):
        make_client(tmp_path, config_dir)


def test_add_and_resolve_question(tmp_path, config_dir):
    c = make_client(tmp_path, config_dir)
    future = (date.today() + timedelta(days=30)).isoformat()
    body = {
        "text": "Will the test suite stay green this month?",
        "resolution_criteria": "Resolves YES if CI is green on the last day.",
        "resolves_at": future,
    }
    r = c.post("/api/questions", json=body)
    assert r.status_code == 201
    qid = r.json()["id"]
    assert qid == "will-the-test-suite-stay-green-this-month"
    assert c.post("/api/questions", json=body).status_code == 409
    past = {**body, "id": "past-q", "resolves_at": "2020-01-01"}
    assert c.post("/api/questions", json=past).status_code == 422

    # resolving needs a run first
    assert c.post(f"/api/questions/{qid}/resolve", json={"outcome": True}).status_code == 400
    roster = c.get("/api/state").json()["engine"]["roster"]
    run_id = c.post(
        "/api/runs", json={"question_id": qid, "rounds": 1, "agent_ids": roster[:3]}
    ).json()["run_id"]
    read_events(c, run_id)
    res = c.post(f"/api/questions/{qid}/resolve", json={"outcome": True})
    assert res.status_code == 200 and res.json()["agents_settled"] == 3
    state = c.get("/api/state").json()
    assert state["track_record"]["n_resolved"] == 1


def test_serves_built_ui(tmp_path, config_dir):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>ui</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    c = make_client(tmp_path, config_dir, static_dir=dist)
    assert c.get("/").text == "<html>ui</html>"
    assert c.get("/runs/abc").text == "<html>ui</html>"  # SPA route
    assert c.get("/assets/app.js").text == "console.log(1)"
    assert c.get("/api/nope").status_code == 404
    assert c.get("/../pyproject.toml").text == "<html>ui</html>"


def test_cli_serve_refuses_public_host_without_password(monkeypatch, capsys):
    from consensus_engine.cli import main

    monkeypatch.delenv("ENGINE_PASSWORD", raising=False)
    monkeypatch.chdir(REPO_ROOT)
    assert main(["serve", "--host", "0.0.0.0"]) == 2
    assert "ENGINE_PASSWORD" in capsys.readouterr().err

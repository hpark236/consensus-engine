"""Engine HTTP server: the live web terminal's backend (FastAPI).

Runs the same engine as the CLI against the live database. There is no mock provider here:
the server only ever calls OpenRouter, and it refuses to open a database that contains
mock-provider runs, so nothing it serves is placeholder data.

Endpoints (JSON under /api):
  GET  /api/health                  readiness, auth requirement, active run (never gated)
  GET  /api/state                   everything the UI renders (same shape as export-ui)
  POST /api/questions               register a question
  POST /api/questions/{id}/resolve  record the outcome, settle simulated credits, score
  POST /api/runs                    launch a run (one at a time)
  GET  /api/runs/{id}/events        live run events as NDJSON (?after=<seq> to resume)
  POST /api/runs/{id}/stop          stop after in-flight calls finish; partial run is saved
  GET  /api/live                    the active or most recent in-memory run

Protection for hosted use: set ENGINE_PASSWORD and every endpoint except /api/health needs
`Authorization: Bearer <password>`. Spend is capped per run (budget) and per rolling 24h
(ENGINE_DAILY_BUDGET_USD). Simulated credits only; there is no money anywhere.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import func, select

from consensus_engine import __version__
from consensus_engine.config import EngineConfig, Settings, load_config
from consensus_engine.llm import Provider
from consensus_engine.marketdata.base import MarketDataSource
from consensus_engine.marketdata.crossvenue import (
    CrossVenueFetcher,
    compare_all,
    load_pairs,
    report_json,
    report_quotes,
)
from consensus_engine.marketdata.http import MarketDataError
from consensus_engine.marketdata.snapshot import snapshot_question
from consensus_engine.models import Question, Resolution, utcnow
from consensus_engine.runner import RunOverrides, RunRejected, execute_run, prepare_run
from consensus_engine.store import RunRow, Store, StoreError
from consensus_engine.ui_export import build_export

log = logging.getLogger(__name__)

VENUES = ("polymarket", "kalshi")
KEEPALIVE_S = 15.0
KEEP_FINISHED = 10
XVENUE_TTL_S = 60.0  # live cross-venue report reuse window
XVENUE_STORE_EVERY_S = 900.0  # store observed quotes at most this often


# --------------------------------------------------------------------------- providers


class ProviderFactory(Protocol):
    name: str

    def problem(self) -> str | None:
        """Why runs cannot start right now (e.g. missing API key), or None if ready."""

    def create(self, concurrency: int) -> Provider: ...


class OpenRouterFactory:
    name = "openrouter"

    def __init__(self, cache_path: Path | None) -> None:
        self.cache_path = cache_path

    def problem(self) -> str | None:
        from consensus_engine.llm.openrouter import API_KEY_ENV

        if not os.environ.get(API_KEY_ENV):
            return f"{API_KEY_ENV} is not set on the engine server"
        return None

    def create(self, concurrency: int) -> Provider:
        from consensus_engine.llm.cache import CachedProvider, ResponseCache
        from consensus_engine.llm.openrouter import OpenRouterProvider

        provider: Provider = OpenRouterProvider.from_env(concurrency=concurrency)
        if self.cache_path is not None:
            provider = CachedProvider(provider, ResponseCache(self.cache_path))
        return provider


SourceFactory = Callable[[Settings, tuple[str, ...]], dict[str, MarketDataSource]]
FetcherFactory = Callable[[], CrossVenueFetcher]


def default_sources(settings: Settings, names: tuple[str, ...]) -> dict[str, MarketDataSource]:
    from consensus_engine.cli_marketdata import make_sources

    return make_sources(settings, names)


# --------------------------------------------------------------------------- live runs


@dataclass
class LiveRun:
    run_id: str
    question_id: str
    started_at: str
    events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    stop_requested: bool = False
    _changed: asyncio.Event = field(default_factory=asyncio.Event)

    def push(self, event: dict[str, Any]) -> None:
        self.events.append({"seq": len(self.events), **event})
        self._wake()

    def finish(self) -> None:
        self.done = True
        self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def follow(self, after: int) -> AsyncIterator[str]:
        i = max(after, 0)
        while True:
            while i < len(self.events):
                yield json.dumps(self.events[i]) + "\n"
                i += 1
            if self.done:
                return
            try:
                await asyncio.wait_for(self._changed.wait(), KEEPALIVE_S)
            except TimeoutError:
                yield "\n"  # keepalive for proxies; clients skip blank lines

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "question_id": self.question_id,
            "started_at": self.started_at,
            "n_events": len(self.events),
            "done": self.done,
            "stop_requested": self.stop_requested,
        }


@dataclass
class Engine:
    store: Store
    config_dir: Path
    db_path: Path
    providers: ProviderFactory
    sources: SourceFactory
    daily_budget_usd: float
    fetchers: FetcherFactory = CrossVenueFetcher
    xvenue: dict[str, Any] | None = None  # last report, with its monotonic timestamp
    xvenue_at: float = -1e18
    xvenue_stored_at: float = -1e18
    xvenue_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    xvenue_error: str | None = None
    runs: dict[str, LiveRun] = field(default_factory=dict)
    active: str | None = None
    tasks: set[asyncio.Task] = field(default_factory=set)

    def config(self) -> EngineConfig:
        return load_config(self.config_dir)  # re-read so config edits apply without restart

    def spent_last_24h(self) -> float:
        since = utcnow() - timedelta(hours=24)
        with self.store.session() as s:
            total = s.exec(
                select(func.coalesce(func.sum(RunRow.cost_usd), 0.0)).where(
                    RunRow.started_at >= since
                )
            ).one()
        return float(total)


# --------------------------------------------------------------------------- request bodies


class RunBody(BaseModel):
    question_id: str
    rounds: int | None = None
    budget_usd: float | None = None
    liquidity_b: float | None = None
    kelly_fraction: float | None = None
    market_informed: bool = False
    agent_ids: list[str] | None = None
    rerun: bool = False


class QuestionBody(BaseModel):
    id: str | None = Field(default=None, description="slug; derived from the text if omitted")
    text: str = Field(min_length=10, max_length=500)
    resolution_criteria: str = Field(min_length=10, max_length=4000)
    resolves_at: date
    context: str = Field(default="", max_length=8000)


class ResolveBody(BaseModel):
    outcome: bool
    note: str = Field(default="", max_length=1000)


# --------------------------------------------------------------------------- app


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-")
    return slug or "question"


def sync_question_files(store: Store, questions_dir: Path) -> list[str]:
    """Register every questions/*.yaml (not candidates/) so the terminal can run them."""
    problems = []
    for path in sorted(questions_dir.glob("*.yaml")):
        try:
            store.upsert_question(Question.from_yaml(path))
        except (StoreError, ValueError) as e:
            problems.append(f"{path.name}: {e}")
    return problems


def assert_live_database(store: Store) -> None:
    with store.session() as s:
        mock = s.exec(select(RunRow.id).where(RunRow.provider == "mock").limit(1)).first()
    if mock is not None:
        raise RuntimeError(
            "this database contains mock-provider runs; the engine server only serves live "
            "data. Point it at the live database (data/consensus.sqlite)."
        )


def create_app(
    *,
    db_path: Path,
    config_dir: Path = Path("config"),
    questions_dir: Path | None = Path("questions"),
    providers: ProviderFactory | None = None,
    sources: SourceFactory = default_sources,
    fetchers: FetcherFactory = CrossVenueFetcher,
    password: str | None = None,
    cors_origins: tuple[str, ...] = (),
    static_dir: Path | None = None,
    snapshot_hours: float = 0.0,
    daily_budget_usd: float = 10.0,
    warm_xvenue: bool = False,
) -> FastAPI:
    settings = load_config(config_dir).settings
    store = Store(db_path, max_quote_staleness_hours=settings.marketdata.max_quote_staleness_hours)
    assert_live_database(store)
    if questions_dir is not None and questions_dir.exists():
        for problem in sync_question_files(store, questions_dir):
            log.warning("question file skipped: %s", problem)
    engine = Engine(
        store=store,
        config_dir=config_dir,
        db_path=db_path,
        providers=providers or OpenRouterFactory(db_path.parent / "llm_cache.sqlite"),
        sources=sources,
        daily_budget_usd=daily_budget_usd,
        fetchers=fetchers,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        loop = None
        if snapshot_hours > 0:
            loop = asyncio.create_task(_snapshot_loop(engine, snapshot_hours))
        if warm_xvenue and (engine.config_dir / "crossvenue.yaml").exists():
            _spawn(engine, _refresh_xvenue(engine))
        yield
        if loop:
            loop.cancel()
        for live in engine.runs.values():
            live.stop_requested = True

    app = FastAPI(title="consensus-engine", version=__version__, lifespan=lifespan)
    app.state.engine = engine

    def require_auth(request: Request) -> None:
        if not password:
            return
        header = request.headers.get("authorization", "")
        token = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
        if not hmac.compare_digest(token.encode(), password.encode()):
            raise HTTPException(401, "engine password required")

    auth = [Depends(require_auth)]

    @app.get("/api/health")
    def health() -> dict:
        return {
            "ok": True,
            "version": __version__,
            "auth_required": bool(password),
            "provider": engine.providers.name,
            "provider_problem": engine.providers.problem(),
            "active_run": engine.active,
            "daily_budget_usd": engine.daily_budget_usd,
        }

    @app.get("/api/state", dependencies=auth)
    def state() -> dict:
        config = engine.config()
        data = build_export(engine.store, config, engine.db_path.name)
        data["engine"] = {
            "provider": engine.providers.name,
            "provider_problem": engine.providers.problem(),
            "active_run": engine.active,
            "spent_last_24h_usd": round(engine.spent_last_24h(), 6),
            "daily_budget_usd": engine.daily_budget_usd,
            "roster": [f"{r.model}::{r.persona}" for r in config.roster()],
        }
        return data

    @app.post("/api/questions", dependencies=auth, status_code=201)
    def add_question(body: QuestionBody) -> dict:
        qid = body.id or slugify(body.text)
        if engine.store.get_question(qid) is not None:
            raise HTTPException(409, f"question id {qid!r} already exists")
        try:
            q = Question(
                id=qid,
                text=body.text.strip(),
                resolution_criteria=body.resolution_criteria.strip(),
                resolves_at=body.resolves_at,
                context=body.context.strip(),
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if q.resolves_at <= utcnow().date():
            raise HTTPException(422, "resolves_at must be in the future (forward testing only)")
        engine.store.upsert_question(q)
        return {"id": q.id}

    @app.post("/api/questions/{question_id}/resolve", dependencies=auth)
    def resolve(question_id: str, body: ResolveBody) -> dict:
        if engine.active is not None:
            raise HTTPException(409, "a run is in progress; resolve after it finishes")
        try:
            report = engine.store.resolve(
                Resolution(question_id=question_id, outcome=body.outcome, note=body.note)
            )
        except StoreError as e:
            raise HTTPException(400, str(e)) from e
        return {
            "question_id": report.question_id,
            "outcome": report.outcome,
            "agents_settled": len(report.agents),
            "external_scored": len(report.external_scores),
            "external_skipped": report.external_skipped,
        }

    @app.post("/api/runs", dependencies=auth, status_code=202)
    async def launch(body: RunBody) -> dict:
        if engine.active is not None:
            raise HTTPException(409, f"run {engine.active} is still in progress")
        problem = engine.providers.problem()
        if problem:
            raise HTTPException(503, problem)
        spent = engine.spent_last_24h()
        if spent >= engine.daily_budget_usd:
            raise HTTPException(
                429,
                f"daily budget reached: ${spent:.2f} of ${engine.daily_budget_usd:.2f} spent "
                "in the last 24 hours",
            )
        question = engine.store.get_question(body.question_id)
        if question is None:
            raise HTTPException(404, f"unknown question {body.question_id!r}")
        overrides = RunOverrides(
            rounds=body.rounds,
            budget_usd=body.budget_usd,
            liquidity_b=body.liquidity_b,
            kelly_fraction=body.kelly_fraction,
            market_informed=body.market_informed,
            agent_ids=body.agent_ids,
        )
        try:
            prepared = prepare_run(
                engine.store, engine.config(), question, overrides, rerun=body.rerun
            )
        except (RunRejected, StoreError) as e:
            raise HTTPException(400, str(e)) from e
        remaining = engine.daily_budget_usd - spent
        if prepared.settings.budget.max_usd_per_run > remaining:
            prepared.settings.budget.max_usd_per_run = remaining

        live = LiveRun(prepared.run_id, question.id, utcnow().isoformat())
        engine.runs[live.run_id] = live
        engine.active = live.run_id
        _trim(engine)

        async def go() -> None:
            settings = prepared.settings
            provider = engine.providers.create(settings.simulation.concurrency)
            srcs = engine.sources(settings, VENUES) if prepared.snapshotting else {}
            try:
                await execute_run(
                    engine.store,
                    prepared,
                    provider,
                    srcs,
                    on_event=live.push,
                    should_stop=lambda: live.stop_requested,
                )
            except Exception as e:  # surfaced to the terminal, never swallowed silently
                log.exception("run %s failed", live.run_id)
                live.push({"type": "run_error", "run_id": live.run_id, "error": str(e)})
            finally:
                await provider.aclose()
                for src in srcs.values():
                    await src.aclose()
                engine.active = None
                live.finish()

        task = asyncio.create_task(go())
        engine.tasks.add(task)
        task.add_done_callback(engine.tasks.discard)
        return {"run_id": live.run_id}

    @app.get("/api/runs/{run_id}/events", dependencies=auth)
    async def events(run_id: str, after: int = 0) -> StreamingResponse:
        live = engine.runs.get(run_id)
        if live is None:
            raise HTTPException(404, "no live event log for this run (see /api/state for runs)")
        return StreamingResponse(
            live.follow(after),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/runs/{run_id}/stop", dependencies=auth)
    def stop(run_id: str) -> dict:
        live = engine.runs.get(run_id)
        if live is None or live.done:
            raise HTTPException(404, "run is not in progress")
        live.stop_requested = True
        return live.summary()

    @app.get("/api/xvenue", dependencies=auth)
    async def xvenue(refresh: bool = False) -> dict:
        """Live Polymarket vs Kalshi comparison over config/crossvenue.yaml (read-only).

        The last report is served immediately; when it is older than XVENUE_TTL_S (or a refresh
        is asked for) a new one is fetched in the background. Only the very first call waits.
        """
        if engine.xvenue is None:
            await _refresh_xvenue(engine)
        else:
            age = asyncio.get_running_loop().time() - engine.xvenue_at
            if (age >= XVENUE_TTL_S or (refresh and age >= 10)) and not engine.xvenue_lock.locked():
                _spawn(engine, _refresh_xvenue(engine))
        if engine.xvenue is None:
            raise HTTPException(502, engine.xvenue_error or "venue data unavailable")
        age = asyncio.get_running_loop().time() - engine.xvenue_at
        busy = engine.xvenue_lock.locked()
        return {**engine.xvenue, "age_seconds": round(age, 1), "refreshing": busy}

    @app.get("/api/live", dependencies=auth)
    def live_run() -> dict | None:
        if engine.active:
            return engine.runs[engine.active].summary()
        if engine.runs:
            return list(engine.runs.values())[-1].summary()
        return None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cors_origins),
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    @app.middleware("http")
    async def private_network(request: Request, call_next):
        # Lets an https site (e.g. the Vercel UI) reach an engine on localhost in Chrome.
        response = await call_next(request)
        if request.headers.get("access-control-request-private-network"):
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    if static_dir is not None and (static_dir / "index.html").exists():
        root = static_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "not found"}, status_code=404)
            target = (root / path).resolve()
            if path and target.is_file() and root in target.parents:
                return FileResponse(target)
            return FileResponse(root / "index.html")

    return app


def _spawn(engine: Engine, coro) -> None:
    task = asyncio.create_task(coro)
    engine.tasks.add(task)
    task.add_done_callback(engine.tasks.discard)


async def _refresh_xvenue(engine: Engine) -> None:
    async with engine.xvenue_lock:
        loop = asyncio.get_running_loop()
        if engine.xvenue is not None and loop.time() - engine.xvenue_at < 10:
            return  # someone refreshed while we waited for the lock
        path = engine.config_dir / "crossvenue.yaml"
        if not path.exists():
            engine.xvenue_error = f"no pairs file at {path}"
            return
        fetcher = engine.fetchers()
        try:
            report = await compare_all(fetcher, load_pairs(path))
        except MarketDataError as e:
            engine.xvenue_error = f"venue data unavailable: {e}"
            return
        except Exception as e:
            log.exception("cross-venue refresh failed")
            engine.xvenue_error = f"cross-venue refresh failed: {type(e).__name__}"
            return
        finally:
            await fetcher.aclose()
        now = loop.time()
        if now - engine.xvenue_stored_at >= XVENUE_STORE_EVERY_S:
            quotes = report_quotes(report)
            if quotes:
                engine.store.save_quotes(quotes, phase="xvenue")
            engine.xvenue_stored_at = now
        engine.xvenue, engine.xvenue_at, engine.xvenue_error = report_json(report), now, None


def _trim(engine: Engine) -> None:
    finished = [rid for rid, r in engine.runs.items() if r.done]
    for rid in finished[:-KEEP_FINISHED]:
        del engine.runs[rid]


async def _snapshot_loop(engine: Engine, hours: float) -> None:
    """Quote every linked, unresolved question on a fixed interval (hosted cron substitute)."""
    while True:
        try:
            settings = engine.config().settings
            srcs = engine.sources(settings, VENUES)
            try:
                for qid in engine.store.linked_question_ids():
                    await snapshot_question(engine.store, srcs, qid)
            finally:
                for src in srcs.values():
                    await src.aclose()
        except Exception:
            log.exception("scheduled snapshot failed")
        await asyncio.sleep(hours * 3600)

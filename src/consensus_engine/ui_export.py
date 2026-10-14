"""Export the store as one JSON document for the web UI (read-only, static snapshot).

The UI never talks to the engine directly; it renders whatever this file contains and labels
the provenance (mock provider vs live models) so placeholder forecasts are never mistaken for
real ones.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sqlmodel import select

from consensus_engine.config import EngineConfig
from consensus_engine.marketdata.compare import build_comparisons
from consensus_engine.models import utcnow
from consensus_engine.scoring import calibration_buckets
from consensus_engine.store import (
    AgentRow,
    ExternalScoreRow,
    PositionRow,
    QuestionRow,
    ResolutionRow,
    RunScoreRow,
    Store,
    as_utc,
)

SCHEMA_VERSION = 2


def _iso(dt: datetime | None) -> str | None:
    return as_utc(dt).isoformat() if dt else None


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(x, nd)


def build_export(store: Store, config: EngineConfig, db_path: str) -> dict:
    s = config.settings
    with store.session() as sess:
        questions = list(sess.exec(select(QuestionRow).order_by(QuestionRow.created_at)))
        agents = list(sess.exec(select(AgentRow).order_by(AgentRow.id)))
        resolutions = {r.question_id: r for r in sess.exec(select(ResolutionRow))}
        run_scores = list(sess.exec(select(RunScoreRow)))
        ext_scores = list(sess.exec(select(ExternalScoreRow)))
        positions: dict[str, list[PositionRow]] = {}
        for pos in sess.exec(select(PositionRow)):
            positions.setdefault(pos.run_id, []).append(pos)

    runs_out: dict[str, dict] = {}
    q_out = []
    quote_history: dict[str, list] = {}
    comparisons = []
    providers: set[str] = set()
    for q in questions:
        runs = store.runs_for_question(q.id)
        refs = store.external_refs(q.id)
        res = resolutions.get(q.id)
        q_out.append(
            {
                "id": q.id,
                "text": q.text,
                "resolution_criteria": q.resolution_criteria,
                "context": q.context,
                "resolves_at": q.resolves_at.isoformat(),
                "created_at": _iso(q.created_at),
                "resolution": (
                    {"outcome": res.outcome, "resolved_at": _iso(res.resolved_at)} if res else None
                ),
                "external_refs": [r.model_dump() for r in refs],
                "run_ids": [r.id for r in runs],
            }
        )
        for run in runs:
            providers.add(run.provider)
            run_settings = json.loads(run.settings_json or "{}")
            runs_out[run.id] = {
                "id": run.id,
                "question_id": q.id,
                "provider": run.provider,
                "mode": run.mode,
                "status": run.status,
                "error": run.error,
                "started_at": _iso(run.started_at),
                "finished_at": _iso(run.finished_at),
                "b": run.b,
                "final_price": _r(run.final_price),
                "blind_average": _r(run.blind_average),
                "reputation_weighted_average": _r(run.reputation_weighted_average),
                "n_agents": run.n_agents,
                "excluded_agents": json.loads(run.excluded_agents_json),
                "cost_usd": _r(run.cost_usd, 6),
                "llm_calls": run.llm_calls,
                "cached_calls": run.cached_calls,
                "rounds": run_settings.get("simulation", {}).get("rounds"),
                "kelly_fraction": run_settings.get("market", {}).get("kelly_fraction"),
                "budget_usd": run_settings.get("budget", {}).get("max_usd_per_run"),
                "failures": json.loads(run.failures_json or "[]"),
                "price_path": [_r(p) for p in json.loads(run.price_path_json)],
                "positions": [
                    {
                        "agent_id": x.agent_id,
                        "yes_shares": _r(x.yes_shares, 3),
                        "no_shares": _r(x.no_shares, 3),
                        "cost_paid": _r(x.cost_paid, 3),
                        "settled": x.settled,
                        "payout": _r(x.payout, 3),
                    }
                    for x in positions.get(run.id, [])
                ],
                "forecasts": [
                    {
                        "agent_id": f.agent_id,
                        "model": f.model,
                        "persona": f.persona,
                        "round": f.round,
                        "p": _r(f.p),
                        "confidence": f.confidence,
                        "rationale": f.rationale,
                        "market_price_seen": _r(f.market_price_seen),
                        "leakage_flag": f.leakage_flag,
                        "reasoning": f.reasoning,
                        "cost_usd": _r(f.cost_usd, 6),
                        "created_at": _iso(f.created_at),
                    }
                    for f in store.forecasts_for_run(run.id)
                ],
                "trades": [
                    {
                        "agent_id": t.agent_id,
                        "round": t.round,
                        "side": t.side,
                        "shares": _r(t.shares, 3),
                        "cost": _r(t.cost, 3),
                        "price_before": _r(t.price_before),
                        "price_after": _r(t.price_after),
                        "belief": _r(t.belief),
                        "bankroll_before": _r(t.bankroll_before, 3),
                        "full_kelly": _r(t.full_kelly),
                        "stake": _r(t.stake, 3),
                        "capped_at_belief": t.capped_at_belief,
                        "created_at": _iso(t.created_at),
                    }
                    for t in sorted(store.trades_for_run(run.id), key=lambda t: t.id or 0)
                ],
            }
        for ref in refs:
            key = f"{ref.source}:{ref.market_id}"
            market = store.get_external_market(ref.source, ref.market_id)
            quote_history[key] = {
                "source": ref.source,
                "market_id": ref.market_id,
                "title": market.title if market else "",
                "url": market.url if market else None,
                "resolution_criteria": market.resolution_criteria if market else "",
                "quotes": [
                    {
                        "t": _iso(x.timestamp),
                        "p": _r(x.probability),
                        "bid": _r(x.best_bid),
                        "ask": _r(x.best_ask),
                        "liquidity_usd": _r(x.liquidity_usd, 0),
                        "open_interest": _r(x.open_interest, 0),
                    }
                    for x in store.quotes(ref.source, ref.market_id)
                ],
            }
        for c in build_comparisons(store, q.id, s.marketdata):
            comparisons.append(
                {
                    "question_id": c.question_id,
                    "mode": c.mode,
                    "run_id": c.run_id,
                    "engine_price": _r(c.engine_price),
                    "reputation_weighted": _r(c.reputation_weighted),
                    "blind_average": _r(c.blind_average),
                    "venue_divergence": _r(c.venue_divergence),
                    "externals": [
                        {
                            "source": e.source,
                            "market_id": e.market_id,
                            "title": e.title,
                            "probability": _r(e.probability),
                            "quote_at": _iso(e.quote_at),
                            "stale": e.stale,
                            "liquidity_usd": _r(e.liquidity_usd, 0),
                            "open_interest": _r(e.open_interest, 0),
                            "depth": e.depth,
                            "divergence": _r(e.divergence),
                            "flag": e.flag,
                        }
                        for e in c.externals
                    ],
                }
            )

    calibration = {}
    for source in ("market", "reputation_weighted", "blind_average"):
        rows = [(r.p, r.outcome) for r in run_scores if r.source == source]
        calibration[source] = [b.__dict__ for b in calibration_buckets(rows)] if rows else []

    live = providers - {"mock"}
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utcnow().isoformat(),
        "source_db": db_path,
        "provenance": "live" if live else ("mock" if providers else "empty"),
        "providers": sorted(providers),
        "config": {
            "models": [
                {
                    "id": m.id,
                    "knowledge_cutoff": m.knowledge_cutoff.isoformat(),
                    "input_usd_per_mtok": m.input_usd_per_mtok,
                    "output_usd_per_mtok": m.output_usd_per_mtok,
                }
                for m in config.models
            ],
            "personas": [{"id": p.id, "name": p.name} for p in config.personas],
            "market": s.market.model_dump(),
            "simulation": s.simulation.model_dump(),
            "marketdata": s.marketdata.model_dump(exclude={"cache_path"}),
            "budget": s.budget.model_dump(),
            "leakage_policy": s.leakage.policy,
        },
        "agents": [
            {
                "id": a.id,
                "model": a.model,
                "persona": a.persona,
                "bankroll": _r(a.bankroll, 2),
                "reputation": _r(a.reputation),
            }
            for a in agents
        ],
        "questions": q_out,
        "runs": runs_out,
        "comparisons": comparisons,
        "external_markets": quote_history,
        "track_record": {
            "n_resolved": len(resolutions),
            "run_scores": [
                {
                    "question_id": r.question_id,
                    "run_id": r.run_id,
                    "mode": r.mode,
                    "source": r.source,
                    "p": _r(r.p),
                    "outcome": r.outcome,
                    "brier": _r(r.brier),
                    "log_loss": _r(r.log_loss),
                }
                for r in run_scores
            ],
            "external_scores": [
                {
                    "question_id": r.question_id,
                    "run_id": r.run_id,
                    "mode": r.mode,
                    "source": r.source,
                    "market_id": r.market_id,
                    "p": _r(r.p),
                    "outcome": r.outcome,
                    "brier": _r(r.brier),
                    "log_loss": _r(r.log_loss),
                }
                for r in ext_scores
            ],
            "calibration": calibration,
        },
    }


def write_export(data: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1))

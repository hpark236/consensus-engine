from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from consensus_engine.marketdata.models import ExternalMarket, ExternalQuote
from consensus_engine.models import ExternalRef, Question, Resolution
from consensus_engine.store import Store, StoreError

from .test_store import make_config, run_and_save

Q = Question(
    id="q-ext",
    text="Will it happen?",
    resolution_criteria="It happens.",
    resolves_at=date(2026, 12, 31),
    external_refs=[{"source": "kalshi", "market_id": "KX-1", "note": "from yaml"}],
)
RUN_TIME = datetime(2026, 10, 13, 12, tzinfo=UTC)


def quote(source, mid, at, liq=None, oi=None, market_id=None):
    return ExternalQuote(
        source=source,
        market_id=market_id or ("KX-1" if source == "kalshi" else "PM-1"),
        timestamp=at,
        midpoint=mid,
        liquidity_usd=liq,
        open_interest=oi,
    )


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "ext.sqlite")


def test_yaml_refs_saved_and_manual_links(store):
    store.upsert_question(Q)
    assert store.external_refs(Q.id) == [
        ExternalRef(source="kalshi", market_id="KX-1", note="from yaml")
    ]
    assert store.add_external_ref(Q.id, ExternalRef(source="polymarket", market_id="PM-1"))
    assert not store.add_external_ref(Q.id, ExternalRef(source="polymarket", market_id="PM-1"))
    assert len(store.external_refs(Q.id)) == 2
    assert store.linked_question_ids() == [Q.id]
    with pytest.raises(StoreError):
        store.add_external_ref("nope", ExternalRef(source="kalshi", market_id="x"))


def test_external_market_upsert(store):
    m = ExternalMarket(
        source="kalshi", id="KX-1", title="t", resolution_criteria="c", status="open"
    )
    store.save_external_market(m)
    store.save_external_market(m.model_copy(update={"status": "resolved", "outcome": True}))
    row = store.get_external_market("kalshi", "KX-1")
    assert row.status == "resolved" and row.outcome is True


def test_quotes_append_only_and_closest(store):
    store.upsert_question(Q)
    store.save_quotes(
        [
            quote("kalshi", 0.40, RUN_TIME - timedelta(hours=3)),
            quote("kalshi", 0.55, RUN_TIME + timedelta(minutes=10)),
        ],
        question_id=Q.id,
    )
    best = store.closest_quote("kalshi", "KX-1", RUN_TIME, timedelta(hours=6))
    assert best.midpoint == 0.55 and best.timestamp.tzinfo is not None
    assert (
        store.closest_quote("kalshi", "KX-1", RUN_TIME + timedelta(days=1), timedelta(hours=6))
        is None
    )
    with store.engine.begin() as conn, pytest.raises(DatabaseError, match="append-only"):
        conn.execute(text("UPDATE external_quotes SET midpoint = 0.9"))


def test_resolve_scores_external_quotes_and_reports_stale(store):
    cfg = make_config()
    run_and_save(store, cfg, question=Q, run_id="run-ext")
    store.add_external_ref(Q.id, ExternalRef(source="polymarket", market_id="PM-1"))
    # finished_at of the run is RUN_TIME (fixed clock); kalshi quote fresh, polymarket stale
    store.save_quotes(
        [quote("kalshi", 0.7, RUN_TIME + timedelta(minutes=1), oi=60000)], question_id=Q.id
    )
    store.save_quotes(
        [quote("polymarket", 0.6, RUN_TIME - timedelta(hours=7), liq=1000)], question_id=Q.id
    )
    report = store.resolve(Resolution(question_id=Q.id, outcome=True))
    (score,) = report.external_scores
    assert score.source == "kalshi" and score.p == 0.7
    assert score.brier == pytest.approx(0.09)
    assert score.mode == "independent"
    assert len(report.external_skipped) == 1 and "polymarket:PM-1" in report.external_skipped[0]


def test_migration_adds_mode_column_to_phase1_database(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE runs (id TEXT PRIMARY KEY, question_id TEXT, provider TEXT, status TEXT)"
    )
    db.commit()
    db.close()
    Store(path)
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(runs)")}
    assert "mode" in cols

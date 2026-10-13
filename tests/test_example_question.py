"""End to end: the shipped example question through the CLI with MockProvider."""

import asyncio
from datetime import UTC, datetime

import pytest

from consensus_engine.benchmark import PolymarketBenchmark
from consensus_engine.cli import EXIT_OK, main
from consensus_engine.config import load_config
from consensus_engine.leakage import is_contaminated
from consensus_engine.models import Question

from .conftest import REPO_ROOT

EXAMPLE = REPO_ROOT / "questions" / "pltr_q3_2026_eps_beat.yaml"


def test_example_question_is_valid_and_forward(config_dir):
    q = Question.from_yaml(EXAMPLE)
    cfg = load_config(config_dir)
    # a forward test: no configured model can already know the answer
    assert not any(is_contaminated(q.resolves_at, m.knowledge_cutoff) for m in cfg.models)


def test_example_question_end_to_end(tmp_path, monkeypatch, config_dir, capsys):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "e2e.sqlite"
    common = ["--config-dir", str(config_dir), "--db", str(db)]
    assert main(["run-question", str(EXAMPLE), "--provider", "mock", *common]) == EXIT_OK
    out = capsys.readouterr().out
    assert "pltr-q3-2026-eps-beat" in out and "status: completed" in out
    assert (
        main(
            [
                "resolve",
                "pltr-q3-2026-eps-beat",
                "yes",
                "--db",
                str(db),
                "--config-dir",
                str(config_dir),
            ]
        )
        == EXIT_OK
    )


def test_benchmark_stub_is_not_implemented():
    with pytest.raises(NotImplementedError):
        asyncio.run(PolymarketBenchmark().price_at("x", datetime.now(UTC)))

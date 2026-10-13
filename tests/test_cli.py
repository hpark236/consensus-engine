import pytest

from consensus_engine.cli import EXIT_OK, EXIT_USAGE, main

QUESTION_YAML = """\
id: cli-test
text: Will the CLI test pass?
resolution_criteria: Resolves YES if pytest reports success.
resolves_at: 2026-12-31
context: |
  Synthetic test question.
"""


@pytest.fixture
def env(tmp_path, monkeypatch, config_dir):
    monkeypatch.chdir(tmp_path)  # so no real .env is ever read
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    q = tmp_path / "q.yaml"
    q.write_text(QUESTION_YAML)
    db = tmp_path / "cli.sqlite"
    base = ["--config-dir", str(config_dir), "--db", str(db)]
    return q, db, base


def test_run_question_then_resolve(env, capsys, config_dir):
    q, db, base = env
    assert main(["run-question", str(q), "--rounds", "2", *base]) == EXIT_OK
    out = capsys.readouterr().out
    assert "status: completed" in out
    assert "Final market price (YES)" in out
    assert "Blind round-0 average" in out
    assert "Final rationales:" in out

    assert (
        main(["resolve", "cli-test", "yes", "--db", str(db), "--config-dir", str(config_dir)])
        == EXIT_OK
    )
    out = capsys.readouterr().out
    assert "Resolved cli-test: YES" in out
    assert "reputation_weighted" in out
    assert "Resolved questions scored so far (market price): 1" in out


def test_rerun_requires_flag(env, capsys):
    q, _, base = env
    assert main(["run-question", str(q), "--rounds", "1", *base]) == EXIT_OK
    assert main(["run-question", str(q), "--rounds", "1", *base]) == EXIT_USAGE
    assert "--rerun" in capsys.readouterr().err
    assert main(["run-question", str(q), "--rounds", "1", "--rerun", *base]) == EXIT_OK


def test_resolved_question_cannot_be_run_again(env, capsys, config_dir):
    q, db, base = env
    main(["run-question", str(q), "--rounds", "1", *base])
    main(["resolve", "cli-test", "no", "--db", str(db), "--config-dir", str(config_dir)])
    assert main(["run-question", str(q), "--rerun", *base]) == EXIT_USAGE
    assert "already resolved" in capsys.readouterr().err
    assert (
        main(["resolve", "cli-test", "no", "--db", str(db), "--config-dir", str(config_dir)])
        == EXIT_USAGE
    )


def test_openrouter_without_key_fails_cleanly(env, capsys):
    q, _, base = env
    assert main(["run-question", str(q), "--provider", "openrouter", *base]) == EXIT_USAGE
    assert "OPENROUTER_API_KEY" in capsys.readouterr().err


def test_budget_abort_exit_code(env, capsys):
    q, _, base = env
    assert main(["run-question", str(q), "--budget", "0.0001", *base]) == 3
    assert "ABORTED" in capsys.readouterr().out


def test_missing_question_file(env, capsys):
    _, _, base = env
    assert main(["run-question", "nope.yaml", *base]) == EXIT_USAGE


def test_mock_runs_default_to_separate_database(tmp_path, monkeypatch, config_dir):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "q.yaml").write_text(QUESTION_YAML)
    args = ["run-question", "q.yaml", "--rounds", "1", "--config-dir", str(config_dir)]
    assert main(args) == EXIT_OK
    assert (tmp_path / "data" / "mock.sqlite").exists()
    assert not (tmp_path / "data" / "consensus.sqlite").exists()

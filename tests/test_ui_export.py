import json

from consensus_engine.cli import EXIT_OK, EXIT_USAGE, main

from .test_marketdata_cli import K_TICKER, env, fixture_sources, run_once  # noqa: F401


def test_export_ui_snapshot(env, capsys, tmp_path):  # noqa: F811
    q, db, common = env
    run_once(q, common)
    assert main(["link-add", "md-test", "kalshi", K_TICKER, "--yes", *common]) == EXIT_OK
    run_once(q, common, "--rerun")
    out = tmp_path / "ui" / "engine.json"
    assert main(["export-ui", "--out", str(out), *common]) == EXIT_OK
    data = json.loads(out.read_text())
    assert data["provenance"] == "mock" and data["providers"] == ["mock"]
    (question,) = data["questions"]
    assert question["id"] == "md-test" and len(question["run_ids"]) == 2
    run = data["runs"][question["run_ids"][-1]]
    assert run["price_path"][0] == 0.5 and run["forecasts"] and run["trades"]
    assert {f["round"] for f in run["forecasts"]} == {0, 1}
    assert data["comparisons"][0]["externals"][0]["source"] == "kalshi"
    assert data["external_markets"][f"kalshi:{K_TICKER}"]["quotes"]
    assert data["track_record"]["n_resolved"] == 0
    assert len(data["agents"]) == 30


def test_export_ui_missing_db(env, capsys, tmp_path):  # noqa: F811
    _, _, common = env
    args = ["export-ui", "--db", str(tmp_path / "nope.sqlite"), "--config-dir", common[-1]]
    assert main(args) == EXIT_USAGE

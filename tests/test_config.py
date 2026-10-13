import os
import socket
from datetime import date

import pytest
from pydantic import ValidationError

from consensus_engine.config import EngineConfig, load_config, load_dotenv


def test_repo_config_loads(config_dir):
    cfg = load_config(config_dir)
    assert cfg.models and cfg.personas
    assert all(isinstance(m.knowledge_cutoff, date) for m in cfg.models)
    # empty roster means every model x persona pair
    assert len(cfg.roster()) == len(cfg.models) * len(cfg.personas)


def test_model_cost():
    cfg = load_config_from_dicts(roster=[])
    m = cfg.models[0]
    assert m.cost_usd(1_000_000, 0) == pytest.approx(1.0)
    assert m.cost_usd(0, 1_000_000) == pytest.approx(2.0)


def test_roster_unknown_model_rejected():
    with pytest.raises(ValidationError):
        load_config_from_dicts(roster=[{"model": "nope", "persona": "p1"}])


def test_explicit_roster_used():
    cfg = load_config_from_dicts(roster=[{"model": "m1", "persona": "p1"}])
    assert [(r.model, r.persona) for r in cfg.roster()] == [("m1", "p1")]


def test_dotenv_does_not_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comment\nCE_TEST_A=from_file\nexport CE_TEST_B='quoted'\nCE_TEST_C=x\n")
    monkeypatch.setenv("CE_TEST_C", "from_env")
    monkeypatch.delenv("CE_TEST_A", raising=False)
    monkeypatch.delenv("CE_TEST_B", raising=False)
    load_dotenv(env)
    assert os.environ["CE_TEST_A"] == "from_file"
    assert os.environ["CE_TEST_B"] == "quoted"
    assert os.environ["CE_TEST_C"] == "from_env"


def test_network_is_blocked():
    with pytest.raises(RuntimeError):
        socket.create_connection(("example.com", 80))


def load_config_from_dicts(roster):
    return EngineConfig(
        models=[
            {
                "id": "m1",
                "knowledge_cutoff": "2026-01-01",
                "input_usd_per_mtok": 1.0,
                "output_usd_per_mtok": 2.0,
            }
        ],
        personas=[{"id": "p1", "name": "P1", "instructions": "be good"}],
        settings={"roster": roster},
    )

"""Load and validate the YAML config files (models, personas, settings) and `.env`."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

DEFAULT_CONFIG_DIR = Path("config")


class ModelConfig(BaseModel):
    id: str
    knowledge_cutoff: date
    input_usd_per_mtok: float = Field(ge=0)
    output_usd_per_mtok: float = Field(ge=0)
    reasoning_effort: Literal["low", "medium", "high"] | None = None

    def cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.input_usd_per_mtok + output_tokens * self.output_usd_per_mtok
        ) / 1_000_000


class Persona(BaseModel):
    id: str
    name: str
    instructions: str


class MarketSettings(BaseModel):
    liquidity_b: float = Field(default=100.0, gt=0)
    initial_bankroll: float = Field(default=1000.0, gt=0)
    kelly_fraction: float = Field(default=0.25, gt=0, le=1)
    min_stake: float = Field(default=1.0, ge=0)


class SimulationSettings(BaseModel):
    rounds: int = Field(default=3, ge=0)
    price_path_len: int = Field(default=10, ge=1)
    temperature: float = Field(default=0.5, ge=0, le=2)
    max_tokens: int = Field(default=1500, gt=0)
    concurrency: int = Field(default=8, gt=0)
    # Off by default: agents must not see external prices. When on, linked Polymarket/Kalshi
    # prices are shown in trading rounds (never round 0) and the run is scored separately.
    market_informed: bool = False


class LeakageSettings(BaseModel):
    policy: Literal["exclude", "flag"] = "exclude"


class BudgetSettings(BaseModel):
    max_usd_per_run: float = Field(default=2.0, gt=0)


class MarketDataSettings(BaseModel):
    snapshot_on_run: bool = True  # quote every linked market at run start and end
    deep_liquidity_usd: float = Field(default=50_000, ge=0)  # Polymarket order book liquidity
    deep_open_interest: float = Field(default=50_000, ge=0)  # Kalshi open interest, contracts
    divergence_flag: float = Field(default=0.10, gt=0, lt=1)
    max_quote_staleness_hours: float = Field(default=6.0, gt=0)
    cache_path: str = "data/marketdata_cache.sqlite"


class RosterEntry(BaseModel):
    model: str
    persona: str


class Settings(BaseModel):
    market: MarketSettings = MarketSettings()
    simulation: SimulationSettings = SimulationSettings()
    leakage: LeakageSettings = LeakageSettings()
    budget: BudgetSettings = BudgetSettings()
    marketdata: MarketDataSettings = MarketDataSettings()
    roster: list[RosterEntry] = []


class EngineConfig(BaseModel):
    models: list[ModelConfig]
    personas: list[Persona]
    settings: Settings

    @model_validator(mode="after")
    def _check_references(self) -> EngineConfig:
        model_ids = [m.id for m in self.models]
        persona_ids = [p.id for p in self.personas]
        if len(set(model_ids)) != len(model_ids):
            raise ValueError("duplicate model id in models.yaml")
        if len(set(persona_ids)) != len(persona_ids):
            raise ValueError("duplicate persona id in personas.yaml")
        for entry in self.settings.roster:
            if entry.model not in model_ids:
                raise ValueError(f"roster references unknown model {entry.model!r}")
            if entry.persona not in persona_ids:
                raise ValueError(f"roster references unknown persona {entry.persona!r}")
        return self

    def model(self, model_id: str) -> ModelConfig:
        return next(m for m in self.models if m.id == model_id)

    def persona(self, persona_id: str) -> Persona:
        return next(p for p in self.personas if p.id == persona_id)

    def roster(self) -> list[RosterEntry]:
        """Explicit roster from settings, or every model x persona pair when none is given."""
        if self.settings.roster:
            return list(self.settings.roster)
        return [RosterEntry(model=m.id, persona=p.id) for m in self.models for p in self.personas]


def _read_yaml(path: Path) -> dict:
    with path.open() as f:
        data = yaml.safe_load(f)
    return data or {}


def load_config(config_dir: Path = DEFAULT_CONFIG_DIR) -> EngineConfig:
    config_dir = Path(config_dir)
    settings = _read_yaml(config_dir / "settings.yaml")
    if settings.get("roster") is None:
        settings["roster"] = []
    return EngineConfig(
        models=_read_yaml(config_dir / "models.yaml")["models"],
        personas=_read_yaml(config_dir / "personas.yaml")["personas"],
        settings=settings,
    )


def load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env loader: KEY=VALUE lines, # comments, never overrides the real environment."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

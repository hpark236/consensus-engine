# consensus-engine

A forecasting engine that reproduces the information-aggregation mechanism of a prediction
market with a population of AI agents trading **simulated credits only**. The output is a
probability for a binary question, not a wager: no real money, deposits, user betting or
payouts exist anywhere in this codebase.

## Setup

```bash
uv sync                     # Python 3.12, installs deps + dev tools
uv run pytest               # all tests, offline, MockProvider only
```

## Run

```bash
# Offline dry run (deterministic fake forecasts, writes to data/mock.sqlite)
uv run consensus-engine run-question questions/pltr_q3_2026_eps_beat.yaml

# Live run through OpenRouter (writes to data/consensus.sqlite)
cp .env.example .env        # then set OPENROUTER_API_KEY
uv run consensus-engine run-question questions/pltr_q3_2026_eps_beat.yaml --provider openrouter

# When the question resolves
uv run consensus-engine resolve pltr-q3-2026-eps-beat yes   # or: no
```

Useful flags for `run-question`: `--rounds N`, `--budget USD`, `--rerun`, `--no-cache`,
`--db PATH`, `--config-dir DIR`. Exit code 3 means the budget cap aborted the run (partial
results are still saved). Mock runs and live runs use separate databases by default so fake
forecasts never touch the real bankrolls, reputations or track record.

## How a run works

1. **Round 0 (blind).** Every agent forecasts independently, with no price and no bankroll.
2. **Rounds 1..N.** Agents see the price, recent price path, their bankroll and previous
   forecast, and return a new belief `p`. The LLM returns only `{p, confidence, rationale}`.
3. **The engine trades.** Fractional Kelly turns `p` vs price `q` and the bankroll into a
   stake, which is converted to shares through the LMSR cost function and capped so the price
   never moves past the agent's own `p`. Trades execute one at a time in a seeded order.
4. **Output.** Final market price, reputation-weighted average of final beliefs, blind
   round-0 average, per-agent rationales.
5. **Resolve.** Positions settle into bankrolls (which persist across questions), every
   agent's final forecast and the three engine outputs are scored (Brier, log loss), and
   reputation is recomputed from each agent's clean history.

**Leakage rule.** Every question has `resolves_at`; every model has `knowledge_cutoff`. A
model whose cutoff is after a question's resolution date is excluded from that question (or
flagged, per `settings.yaml`), and flagged forecasts never count toward reputation.

## Config

| File | What |
| --- | --- |
| `config/models.yaml` | OpenRouter model ids, knowledge cutoffs, $/M token prices |
| `config/personas.yaml` | reasoning personas layered on top of models |
| `config/settings.yaml` | LMSR `b`, bankroll, Kelly fraction, rounds, leakage policy, budget cap, roster |

An agent is a (model, persona) pair. With an empty roster that is every model x persona
(6 x 5 = 30 agents, 120 LLM calls per 3-round run).

## Layout

```
src/consensus_engine/
  models.py       Pydantic domain models
  config.py       YAML config + .env loading
  lmsr.py         LMSR market maker (pure math)
  kelly.py        fractional Kelly trade sizing (pure math)
  scoring.py      Brier, log loss, calibration buckets, reputation weights
  leakage.py      knowledge-cutoff rule
  llm/            provider interface, prompts, MockProvider, OpenRouterProvider, response cache
  simulation.py   one-question runner
  store.py        SQLite persistence (SQLModel), resolution and settlement
  benchmark.py    public-market benchmark interface (stub)
  cli.py          run-question, resolve
```

## Cost and safety controls

- Hard per-run USD cap from token counts x configured prices (`budget.max_usd_per_run`).
- `max_tokens` per call, configurable rounds and roster.
- LLM replies cached by (model, prompt hash) in `data/llm_cache.sqlite` for reproducible reruns.
- API keys only from the environment / `.env` (gitignored).
- Forecasts and trades are append-only (SQLite triggers reject UPDATE/DELETE).

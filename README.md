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

## Public market data (read-only)

Polymarket (Gamma + CLOB) and Kalshi public endpoints only: no authentication, no API keys, no
order placement, no wallet or account code. All prices are normalised to probabilities.

```bash
# Find candidate markets on both venues; with --question, see our resolution criteria side by
# side with each candidate's and confirm links one by one (nothing is saved without a "y")
uv run consensus-engine link-search "palantir earnings" --question pltr-q3-2026-eps-beat
uv run consensus-engine link-add pltr-q3-2026-eps-beat kalshi <TICKER>   # one known market

uv run consensus-engine snapshot                  # quote every linked, unresolved question
uv run consensus-engine compare pltr-q3-2026-eps-beat
uv run consensus-engine import-markets --limit 20 # candidate questions -> questions/candidates/
```

- Every `run-question` on a linked question stores a quote per linked market at run start and
  run end, tagged with the run id.
- Agents never see external prices unless `simulation.market_informed: true` (or
  `--market-informed`). Those runs are stored with mode `market_informed` and scored separately.
- `compare` flags divergence from a thin market (possible edge) separately from a deep market
  (engine likely wrong). Thresholds live under `marketdata:` in `config/settings.yaml`.
- `resolve` scores each linked market with the same Brier/log loss, using the quote closest to
  the run's forecast time; quotes more than `max_quote_staleness_hours` away are not scored.
- Binary markets only. Markets with more than two outcomes and Kalshi multivariate combos are
  skipped and logged; binary members of multi-outcome events are kept and tagged.
- Build price history on a schedule, e.g. hourly cron:
  `0 * * * * cd ~/consensus-engine && uv run consensus-engine snapshot >> data/snapshot.log 2>&1`
- Tests run against real responses recorded once by `scripts/record_fixtures.py`, the only code
  that touches the network.

## Web UI and engine server

Two sites are built from one codebase in `web/` (Vite + React + Tailwind + React Bits):

- **Engine site** (the real one): talks to the engine server, shows only stored and live data,
  and flags anything empty or not built. The bundle is checked for demo content on every build.
- **Demo site** (Wizard of Oz): the same UI driven by a scripted engine in `web/src/demo/`.
  No model is called; agents, reasoning, runs and outcomes are scripted.

Pages: simulation terminal (launch a run, watch every forecast, trade and the consensus live,
open any agent's round-by-round reasoning and Kelly sizing), runs and replays, agents, questions
(register and resolve), markets (cross-venue), track record, mechanism lab, how it works, API.

```bash
# Engine server: live data only (data/consensus.sqlite), OpenRouter only, no mock provider.
uv run consensus-engine serve                 # http://127.0.0.1:8000, serves web/dist if built

cd web && npm install
npm run build && cd ..                        # engine site, served by the server above
cd web && npm run dev                         # or dev mode: /api is proxied to :8000
npm run dev:demo                              # demo site in dev mode
npm run build:demo                            # demo site static build in dist-demo/
```

The server refuses a database that contains mock-provider runs. Hosting it publicly requires
`ENGINE_PASSWORD` (every endpoint except `/api/health` then needs it). Other settings:
`ENGINE_DAILY_BUDGET_USD` (rolling 24h spend cap, default 10), `ENGINE_SNAPSHOT_HOURS`
(scheduled venue snapshots, default off), `ENGINE_CORS_ORIGINS` (extra UI origins).

**Hosted (Railway):** the `Dockerfile` builds the engine site and runs the server on one origin.
Attach a volume at `/data` and set `OPENROUTER_API_KEY` and `ENGINE_PASSWORD` in Railway's
variables. The Vercel engine site points at it through `VITE_ENGINE_URL` (or per browser, via
the Connect dialog in the nav).

`export-ui` still writes a static JSON snapshot of any database for offline inspection.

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
  marketdata/     read-only Polymarket + Kalshi clients, linking, snapshots, compare, importer
  benchmark.py    original phase 1 benchmark interface stub (superseded by marketdata/)
  cli.py          run-question, resolve (+ cli_marketdata.py for the market data commands)
```

## Cost and safety controls

- Hard per-run USD cap from token counts x configured prices (`budget.max_usd_per_run`).
- `max_tokens` per call, configurable rounds and roster.
- LLM replies cached by (model, prompt hash) in `data/llm_cache.sqlite` for reproducible reruns.
- API keys only from the environment / `.env` (gitignored).
- Forecasts and trades are append-only (SQLite triggers reject UPDATE/DELETE).

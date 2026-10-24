// Mirrors consensus_engine/ui_export.py (schema_version 2) and the server's run events.

export type Provenance = "live" | "mock" | "empty";
export type Mode = "independent" | "market_informed";
export type Venue = "polymarket" | "kalshi";

export interface ModelInfo {
  id: string;
  knowledge_cutoff: string;
  input_usd_per_mtok: number;
  output_usd_per_mtok: number;
}

export interface Forecast {
  agent_id: string;
  model: string;
  persona: string;
  round: number;
  p: number;
  confidence: "low" | "medium" | "high";
  rationale: string;
  market_price_seen: number | null;
  leakage_flag: boolean;
  reasoning: string | null;
  cost_usd: number;
  created_at: string | null;
}

export interface Trade {
  agent_id: string;
  round: number;
  side: "YES" | "NO";
  shares: number;
  cost: number;
  price_before: number;
  price_after: number;
  belief: number | null;
  bankroll_before: number | null;
  full_kelly: number | null;
  stake: number | null;
  capped_at_belief: boolean | null;
  created_at: string | null;
}

export interface Position {
  agent_id: string;
  yes_shares: number;
  no_shares: number;
  cost_paid: number;
  settled: boolean;
  payout: number | null;
}

export interface Run {
  id: string;
  question_id: string;
  provider: string;
  mode: Mode;
  status: string;
  error: string | null;
  started_at: string;
  finished_at: string;
  b: number;
  final_price: number;
  blind_average: number | null;
  reputation_weighted_average: number | null;
  n_agents: number;
  excluded_agents: string[];
  cost_usd: number;
  llm_calls: number;
  cached_calls: number;
  rounds: number | null;
  kelly_fraction: number | null;
  budget_usd: number | null;
  failures: { agent_id: string; round: number; error: string }[];
  price_path: number[];
  positions: Position[];
  forecasts: Forecast[];
  trades: Trade[];
}

export interface ExternalRef {
  source: Venue;
  market_id: string;
  note: string;
}

export interface Question {
  id: string;
  text: string;
  resolution_criteria: string;
  context: string;
  resolves_at: string;
  created_at: string;
  resolution: { outcome: boolean; resolved_at: string } | null;
  external_refs: ExternalRef[];
  run_ids: string[];
}

export interface ExternalView {
  source: Venue;
  market_id: string;
  title: string;
  probability: number | null;
  quote_at: string | null;
  stale: boolean;
  liquidity_usd: number | null;
  open_interest: number | null;
  depth: "deep" | "thin" | "unknown";
  divergence: number | null;
  flag: string | null;
}

export interface Comparison {
  question_id: string;
  mode: Mode;
  run_id: string;
  engine_price: number;
  reputation_weighted: number | null;
  blind_average: number | null;
  venue_divergence: number | null;
  externals: ExternalView[];
}

export interface ExternalMarket {
  source: Venue;
  market_id: string;
  title: string;
  url: string | null;
  resolution_criteria: string;
  quotes: {
    t: string;
    p: number | null;
    bid: number | null;
    ask: number | null;
    liquidity_usd: number | null;
    open_interest: number | null;
  }[];
}

export interface Bucket {
  lower: number;
  upper: number;
  count: number;
  mean_p: number | null;
  observed_freq: number | null;
}

export interface EngineExport {
  schema_version: number;
  generated_at: string;
  source_db: string;
  provenance: Provenance;
  providers: string[];
  config: {
    models: ModelInfo[];
    personas: { id: string; name: string }[];
    market: { liquidity_b: number; initial_bankroll: number; kelly_fraction: number; min_stake: number };
    simulation: { rounds: number; market_informed: boolean; max_tokens: number; concurrency: number };
    marketdata: {
      deep_liquidity_usd: number;
      deep_open_interest: number;
      divergence_flag: number;
      max_quote_staleness_hours: number;
    };
    budget: { max_usd_per_run: number };
    leakage_policy: string;
  };
  agents: { id: string; model: string; persona: string; bankroll: number; reputation: number }[];
  questions: Question[];
  runs: Record<string, Run>;
  comparisons: Comparison[];
  external_markets: Record<string, ExternalMarket>;
  track_record: {
    n_resolved: number;
    run_scores: { question_id: string; source: string; mode: Mode; p: number; outcome: boolean; brier: number; log_loss: number }[];
    external_scores: { question_id: string; source: Venue; p: number; outcome: boolean; brier: number; log_loss: number }[];
    calibration: Record<string, Bucket[]>;
  };
  /** Present when the data comes from a running engine server (or the demo). */
  engine?: EngineInfo;
}

export interface EngineInfo {
  provider: string;
  provider_problem: string | null;
  active_run: string | null;
  spent_last_24h_usd: number;
  daily_budget_usd: number;
  roster: string[];
}

export interface Health {
  ok: boolean;
  version: string;
  auth_required: boolean;
  provider: string;
  provider_problem: string | null;
  active_run: string | null;
  daily_budget_usd: number;
}

export interface RunRequest {
  question_id: string;
  rounds?: number;
  budget_usd?: number;
  liquidity_b?: number;
  kelly_fraction?: number;
  market_informed?: boolean;
  agent_ids?: string[];
  rerun?: boolean;
}

export interface NewQuestion {
  id?: string;
  text: string;
  resolution_criteria: string;
  resolves_at: string;
  context?: string;
}

// ------------------------------------------------------------------ live run events

interface EventBase {
  seq?: number;
  run_id: string;
  t: string;
}

export interface Participant {
  agent_id: string;
  model: string;
  persona: string;
  bankroll: number;
  reputation: number;
  leakage_flag: boolean;
}

export type RunStartedEvent = EventBase & {
  type: "run_started";
  question_id: string;
  question_text: string;
  mode: Mode;
  rounds: number;
  b: number;
  kelly_fraction: number;
  budget_usd: number;
  price: number;
  participants: Participant[];
  excluded: string[];
  external: { source: Venue; probability: number }[];
};

export type ForecastEvent = EventBase & {
  type: "forecast";
  agent_id: string;
  model: string;
  persona: string;
  round: number;
  p: number;
  previous_p: number | null;
  confidence: "low" | "medium" | "high";
  rationale: string;
  reasoning: string | null;
  market_price_seen: number | null;
  cost_usd: number;
  cached: boolean;
  attempts: number;
  input_tokens: number;
  output_tokens: number;
  spent_usd: number;
};

export type TradeEvent = EventBase & {
  type: "trade";
  agent_id: string;
  round: number;
  side: "YES" | "NO";
  shares: number;
  cost: number;
  price_before: number;
  price_after: number;
  belief: number | null;
  bankroll_before: number | null;
  bankroll_after: number | null;
  full_kelly: number | null;
  stake: number | null;
  capped_at_belief: boolean | null;
  kelly_fraction: number | null;
};

export type HoldEvent = EventBase & { type: "hold"; agent_id: string; round: number; belief: number; price: number; bankroll: number; reason: string };

export type RunFinishedEvent = EventBase & {
  type: "run_finished";
  status: "completed" | "aborted_budget" | "aborted_user";
  error: string | null;
  final_price: number;
  blind_average: number | null;
  reputation_weighted_average: number | null;
  spent_usd: number;
  llm_calls: number;
  cached_calls: number;
  n_trades: number;
  n_failures: number;
};

export type SnapshotEvent = EventBase & {
  type: "snapshot";
  phase: "run_start" | "run_end";
  quotes: { source: Venue; market_id: string; probability: number | null; liquidity_usd: number | null; open_interest: number | null; t: string }[];
  errors: string[];
};

export type EngineEvent =
  | RunStartedEvent
  | ForecastEvent
  | TradeEvent
  | HoldEvent
  | RunFinishedEvent
  | SnapshotEvent
  | (EventBase & { type: "round_started"; round: number; price: number | null })
  | (EventBase & { type: "round_finished"; round: number; price: number | null; spent_usd: number; n_trades: number })
  | (EventBase & { type: "agent_failed"; agent_id: string; round: number; error: string })
  | (EventBase & { type: "run_error"; error: string });

// Live Polymarket vs Kalshi comparison (GET /api/xvenue). Prices are YES probabilities.
export type XVenueLeg = {
  market_id: string;
  label: string;
  bid: number | null;
  ask: number | null;
  mid: number | null;
  bid_size: number | null;
  ask_size: number | null;
  depth: number | null;
  volume: number | null;
};

export type XVenueEdge = {
  buy_on: Venue;
  gross: number;
  net: number;
  contracts: number | null;
  profit_usd: number | null;
  days: number | null;
  annualized: number | null;
};

export type XVenueOutcome = {
  label: string;
  kalshi: XVenueLeg;
  polymarket: XVenueLeg;
  gap: number | null;
  outside_spread: boolean;
  edge: XVenueEdge | null;
};

export type XVenueEvent = {
  id: string;
  group: string;
  title: string;
  kalshi_title: string;
  kalshi_event: string;
  polymarket_event: string;
  note: string;
  error: string | null;
  observed_at: string | null;
  kalshi_sum_mid: number | null;
  polymarket_sum_mid: number | null;
  kalshi_unmatched: string[];
  polymarket_unmatched: string[];
  outcomes: XVenueOutcome[];
};

export type XVenueReport = {
  observed_at: string;
  polymarket_fee_rate: number;
  kalshi_fee_rate: number;
  /** Set by the demo build: a recorded snapshot, not a live fetch. */
  recorded?: boolean;
  summary: {
    events: number;
    events_failed: number;
    outcomes_compared: number;
    mean_abs_gap: number | null;
    median_abs_gap: number | null;
    p90_abs_gap: number | null;
    max_abs_gap: number | null;
    outside_spread: number;
    crossed_gross: number;
    crossed_after_fees: number;
    executable_profit_usd: number;
    crossed_material: number;
    material_profit_usd: number;
    polymarket_higher: number;
    kalshi_higher: number;
    mean_gap_by_price: { lo: number; hi: number; n: number; mean_gap: number | null }[];
  };
  events: XVenueEvent[];
};

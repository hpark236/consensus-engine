// Mirrors consensus_engine/ui_export.py (schema_version 1).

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
}

export interface Trade {
  agent_id: string;
  round: number;
  side: "YES" | "NO";
  shares: number;
  cost: number;
  price_before: number;
  price_after: number;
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
  price_path: number[];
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
}

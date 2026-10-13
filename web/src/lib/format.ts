import type { EngineExport, Run } from "./types";

export const pct = (p: number | null | undefined, digits = 1) =>
  p == null ? "n/a" : `${(p * 100).toFixed(digits)}%`;
export const prob = (p: number | null | undefined) => (p == null ? "n/a" : p.toFixed(3));
export const signed = (x: number | null | undefined, digits = 3) =>
  x == null ? "n/a" : `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(digits)}`;
export const usd = (x: number) =>
  x >= 1e6 ? `$${(x / 1e6).toFixed(2)}M` : x >= 1e3 ? `$${(x / 1e3).toFixed(1)}k` : `$${x.toFixed(0)}`;
export const compact = (x: number) =>
  x >= 1e6 ? `${(x / 1e6).toFixed(2)}M` : x >= 1e3 ? `${(x / 1e3).toFixed(1)}k` : x.toFixed(0);

export const shortModel = (id: string) => id.split("/").pop() ?? id;

export function personaName(data: EngineExport, id: string) {
  return data.config.personas.find((p) => p.id === id)?.name ?? id;
}

export function utcStamp(iso: string) {
  const d = new Date(iso);
  return `${d.toISOString().slice(0, 10)} ${d.toISOString().slice(11, 16)} UTC`;
}

export function daysUntil(isoDate: string, from = new Date()) {
  const target = new Date(`${isoDate}T00:00:00Z`).getTime();
  return Math.ceil((target - from.getTime()) / 86_400_000);
}

/** Per-agent summary for one run: blind belief, final belief, trades, credits committed. */
export function agentRows(run: Run) {
  const byAgent = new Map<
    string,
    { id: string; model: string; persona: string; beliefs: number[]; final: number; blind: number | null; rationale: string; confidence: string; trades: number; committed: number; leakage: boolean }
  >();
  const rounds = Math.max(0, ...run.forecasts.map((f) => f.round));
  for (const f of run.forecasts) {
    let row = byAgent.get(f.agent_id);
    if (!row) {
      row = { id: f.agent_id, model: f.model, persona: f.persona, beliefs: new Array(rounds + 1).fill(NaN), final: f.p, blind: null, rationale: f.rationale, confidence: f.confidence, trades: 0, committed: 0, leakage: f.leakage_flag };
      byAgent.set(f.agent_id, row);
    }
    row.beliefs[f.round] = f.p;
    if (f.round === 0) row.blind = f.p;
    // forecasts arrive ordered by round, so the last one seen is the agent's final belief
    row.final = f.p;
    row.rationale = f.rationale;
    row.confidence = f.confidence;
  }
  for (const t of run.trades) {
    const row = byAgent.get(t.agent_id);
    if (row) {
      row.trades += 1;
      row.committed += t.cost;
    }
  }
  return [...byAgent.values()];
}

/** Index in price_path where each trading round starts (price_path[0] is the opening 0.5). */
export function roundStarts(run: Run) {
  const starts: { round: number; index: number }[] = [];
  run.trades.forEach((t, i) => {
    if (!starts.length || starts[starts.length - 1].round !== t.round) starts.push({ round: t.round, index: i });
  });
  return starts;
}

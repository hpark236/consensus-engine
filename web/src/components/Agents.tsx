import { useMemo, useState } from "react";
import SpotlightCard from "./reactbits/SpotlightCard";
import type { EngineExport, Run } from "../lib/types";
import { agentRows, pct, personaName, shortModel } from "../lib/format";
import { Card, CardTitle, Section, Tag } from "./ui";

type Sort = "moved" | "final" | "committed";

export function Agents({ data, run }: { data: EngineExport; run: Run }) {
  const rows = useMemo(() => agentRows(run), [run]);
  const [model, setModel] = useState("all");
  const [persona, setPersona] = useState("all");
  const [sort, setSort] = useState<Sort>("moved");
  const [showAll, setShowAll] = useState(false);
  const models = [...new Set(rows.map((r) => r.model))];
  const personas = [...new Set(rows.map((r) => r.persona))];

  const visible = rows
    .filter((r) => (model === "all" || r.model === model) && (persona === "all" || r.persona === persona))
    .sort((a, b) =>
      sort === "final" ? b.final - a.final : sort === "committed" ? b.committed - a.committed : Math.abs(b.final - (b.blind ?? b.final)) - Math.abs(a.final - (a.blind ?? a.final)),
    );

  const leaderboard = [...data.agents].sort((a, b) => b.bankroll - a.bankroll || b.reputation - a.reputation);
  const initial = data.config.market.initial_bankroll;

  return (
    <Section
      id="agents"
      kicker="03 / Agents"
      title="Every forecaster, every rationale"
      intro="Each agent is a model paired with a persona. The model supplies only a probability, a confidence level and a short rationale; trade size is computed by the engine, so no model can bet arbitrarily."
    >
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-xs text-muted">
          Model
          <select value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="all">All models</option>
            {models.map((m) => (
              <option key={m} value={m}>
                {shortModel(m)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-muted">
          Persona
          <select value={persona} onChange={(e) => setPersona(e.target.value)}>
            <option value="all">All personas</option>
            {personas.map((p) => (
              <option key={p} value={p}>
                {personaName(data, p)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-muted">
          Sort
          <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            <option value="moved">Most changed since blind</option>
            <option value="final">Highest final belief</option>
            <option value="committed">Most credits committed</option>
          </select>
        </label>
        <span className="text-xs text-muted">{visible.length} shown</span>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {(showAll ? visible : visible.slice(0, 9)).map((a) => {
          const delta = a.final - (a.blind ?? a.final);
          return (
            <SpotlightCard key={a.id} className="!rounded-2xl !p-5" spotlightColor="rgba(57, 135, 229, 0.22)" theme="dark" style={{ ["--spotlight-card-surface" as string]: "#0e1117" }}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate font-mono text-xs text-engine">{shortModel(a.model)}</div>
                  <div className="text-sm font-semibold text-ink">{personaName(data, a.persona)}</div>
                </div>
                <div className="flex shrink-0 gap-1">
                  <Tag>{a.confidence}</Tag>
                  {a.leakage && <Tag tone="critical">leakage</Tag>}
                </div>
              </div>
              <div className="mt-4 flex items-end gap-3">
                <div>
                  <div className="text-[11px] text-muted">blind</div>
                  <div className="text-lg text-ink-2">{pct(a.blind, 0)}</div>
                </div>
                <div className="pb-1.5 text-muted">to</div>
                <div>
                  <div className="text-[11px] text-muted">final</div>
                  <div className="text-2xl font-semibold text-ink">{pct(a.final, 0)}</div>
                </div>
                <div className="ml-auto text-right">
                  <div className="text-[11px] text-muted">change</div>
                  <div className="tnum text-sm text-ink-2">
                    {delta >= 0 ? "+" : "−"}
                    {Math.abs(delta * 100).toFixed(1)} pts
                  </div>
                </div>
              </div>
              <div className="mt-3 h-1.5 rounded bg-grid">
                <div className="relative h-1.5">
                  {a.blind != null && <span className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-ink-2 bg-surface" style={{ left: `${a.blind * 100}%` }} />}
                  <span className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-engine" style={{ left: `${a.final * 100}%` }} />
                </div>
              </div>
              <div className="mt-3 flex justify-between text-xs text-muted">
                <span className="tnum">{a.trades} trades</span>
                <span className="tnum">{a.committed.toFixed(0)} credits committed</span>
              </div>
              <p className="mt-3 line-clamp-3 border-t border-line pt-3 text-xs leading-relaxed text-ink-2">{a.rationale}</p>
            </SpotlightCard>
          );
        })}
      </div>

      {visible.length > 9 && (
        <div className="mt-4 flex justify-center">
          <button onClick={() => setShowAll((v) => !v)} className="rounded-lg border border-line px-4 py-2 text-xs text-ink-2 transition hover:border-engine/60 hover:text-ink">
            {showAll ? "Show fewer agents" : `Show all ${visible.length} agents`}
          </button>
        </div>
      )}

      <Card className="mt-6">
        <CardTitle note={data.track_record.n_resolved ? `${data.track_record.n_resolved} resolved questions` : "reputation stays at 1.000 until a question resolves"}>Bankroll and reputation leaderboard</CardTitle>
        <div className="max-h-80 overflow-auto">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface text-muted">
              <tr>
                <th className="py-2 text-left font-medium">#</th>
                <th className="py-2 text-left font-medium">Model</th>
                <th className="py-2 text-left font-medium">Persona</th>
                <th className="py-2 text-right font-medium">Cash credits</th>
                <th className="py-2 text-right font-medium">vs start</th>
                <th className="py-2 text-right font-medium">Reputation</th>
              </tr>
            </thead>
            <tbody>
              {leaderboard.map((a, i) => (
                <tr key={a.id} className="border-t border-line text-ink-2">
                  <td className="tnum py-1.5">{i + 1}</td>
                  <td className="py-1.5 font-mono">{shortModel(a.model)}</td>
                  <td className="py-1.5">{personaName(data, a.persona)}</td>
                  <td className="tnum py-1.5 text-right text-ink">{a.bankroll.toFixed(1)}</td>
                  <td className="tnum py-1.5 text-right">{(a.bankroll - initial).toFixed(1)}</td>
                  <td className="tnum py-1.5 text-right">{a.reputation.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-muted">Cash falls as agents buy positions; it returns at settlement when questions resolve. Credits are simulated and have no monetary value.</p>
      </Card>
    </Section>
  );
}

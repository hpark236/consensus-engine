import { useMemo, useState } from "react";
import SpotlightCard from "../components/reactbits/SpotlightCard";
import { RoundCard } from "../components/terminal/AgentDrawer";
import { Card, Empty, Page, PageHeader, Stat, Tag } from "../components/ui";
import { useData } from "../lib/data";
import { eventsFromRun } from "../lib/runstate";
import { Link, agentPath, questionPath, runPath, useTitle } from "../lib/router";
import { pct, personaName, shortModel, utcStamp } from "../lib/format";
import type { EngineExport, ForecastEvent, HoldEvent, TradeEvent } from "../lib/types";

function activity(data: EngineExport) {
  const out = new Map<string, { forecasts: number; trades: number; runs: Set<string>; committed: number }>();
  for (const run of Object.values(data.runs)) {
    for (const f of run.forecasts) {
      const a = out.get(f.agent_id) ?? { forecasts: 0, trades: 0, runs: new Set(), committed: 0 };
      a.forecasts += 1;
      a.runs.add(run.id);
      out.set(f.agent_id, a);
    }
    for (const t of run.trades) {
      const a = out.get(t.agent_id);
      if (a) {
        a.trades += 1;
        a.committed += t.cost;
      }
    }
  }
  return out;
}

type Sort = "bankroll" | "reputation" | "trades";

export function AgentsPage() {
  useTitle("Agents");
  const { data } = useData();
  const [sort, setSort] = useState<Sort>("bankroll");
  const [model, setModel] = useState("all");
  const act = useMemo(() => (data ? activity(data) : new Map()), [data]);
  if (!data) return null;
  const initial = data.config.market.initial_bankroll;
  const rows = data.agents
    .filter((a) => model === "all" || a.model === model)
    .sort((a, b) => (sort === "bankroll" ? b.bankroll - a.bankroll : sort === "reputation" ? b.reputation - a.reputation : (act.get(b.id)?.trades ?? 0) - (act.get(a.id)?.trades ?? 0)));
  const top = [...data.agents].sort((a, b) => b.reputation - a.reputation || b.bankroll - a.bankroll).slice(0, 3);
  const resolved = data.track_record.n_resolved;

  return (
    <Page>
      <PageHeader
        kicker="Agents"
        title="Forecasters with persistent bankrolls"
        intro="Each agent is one model paired with one persona. Bankrolls carry across questions, so agents that forecast well accumulate capital and move prices more; reputation is derived from scored history."
      />
      {data.agents.length === 0 ? (
        <Empty title="No agents yet">Agents are created from the roster the first time a run starts.</Empty>
      ) : (
        <>
          {resolved === 0 && (
            <div className="mb-4">
              <Empty title="Reputation is flat">No question has resolved yet, so every agent's reputation is still 1.000 and bankrolls only reflect credits committed to open positions.</Empty>
            </div>
          )}
          {resolved > 0 && (
            <div className="mb-6 grid gap-3 md:grid-cols-3">
              {top.map((a, i) => (
                <Link key={a.id} to={agentPath(a.id)}>
                  <SpotlightCard className="!rounded-2xl !p-5" spotlightColor="rgba(57, 135, 229, 0.22)" theme="dark" style={{ ["--spotlight-card-surface" as string]: "#0e1117" }}>
                    <div className="font-mono text-[11px] text-muted">#{i + 1} by reputation</div>
                    <div className="mt-1 font-mono text-sm text-engine">{shortModel(a.model)}</div>
                    <div className="text-sm font-semibold text-ink">{personaName(data, a.persona)}</div>
                    <div className="mt-3 flex justify-between text-xs text-ink-2">
                      <span>reputation {a.reputation.toFixed(3)}</span>
                      <span className="tnum">{a.bankroll.toFixed(0)} cr</span>
                    </div>
                  </SpotlightCard>
                </Link>
              ))}
            </div>
          )}
          <Card>
            <div className="mb-4 flex flex-wrap items-center gap-3">
              <h2 className="text-sm font-semibold">Leaderboard</h2>
              <select value={model} onChange={(e) => setModel(e.target.value)} className="ml-auto text-xs">
                <option value="all">All models</option>
                {data.config.models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {shortModel(m.id)}
                  </option>
                ))}
              </select>
              <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} className="text-xs">
                <option value="bankroll">Sort: cash</option>
                <option value="reputation">Sort: reputation</option>
                <option value="trades">Sort: trades</option>
              </select>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-sm">
                <thead className="text-xs text-muted">
                  <tr>
                    <th className="py-2 text-left font-medium">Agent</th>
                    <th className="py-2 text-right font-medium">Cash credits</th>
                    <th className="py-2 text-right font-medium">vs start</th>
                    <th className="py-2 text-right font-medium">Reputation</th>
                    <th className="py-2 text-right font-medium">Runs</th>
                    <th className="py-2 text-right font-medium">Forecasts</th>
                    <th className="py-2 text-right font-medium">Trades</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((a) => {
                    const x = act.get(a.id);
                    return (
                      <tr key={a.id} className="border-t border-line text-ink-2 hover:bg-surface-2/40">
                        <td className="py-2">
                          <Link to={agentPath(a.id)} className="hover:underline">
                            <span className="font-mono text-engine">{shortModel(a.model)}</span>
                            <span className="text-muted"> . </span>
                            <span className="text-ink">{personaName(data, a.persona)}</span>
                          </Link>
                        </td>
                        <td className="tnum py-2 text-right text-ink">{a.bankroll.toFixed(1)}</td>
                        <td className="tnum py-2 text-right">{(a.bankroll - initial >= 0 ? "+" : "−") + Math.abs(a.bankroll - initial).toFixed(1)}</td>
                        <td className="tnum py-2 text-right">{a.reputation.toFixed(3)}</td>
                        <td className="tnum py-2 text-right">{x?.runs.size ?? 0}</td>
                        <td className="tnum py-2 text-right">{x?.forecasts ?? 0}</td>
                        <td className="tnum py-2 text-right">{x?.trades ?? 0}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-3 text-xs text-muted">Cash falls as agents buy positions and comes back at settlement when questions resolve. Credits are simulated and have no monetary value.</p>
          </Card>
        </>
      )}
    </Page>
  );
}

export function AgentPage({ id }: { id: string }) {
  const { data } = useData();
  useTitle("Agent");
  const history = useMemo(() => {
    if (!data) return [];
    return Object.values(data.runs)
      .filter((r) => r.forecasts.some((f) => f.agent_id === id))
      .sort((a, b) => b.started_at.localeCompare(a.started_at))
      .map((run) => {
        const evs = eventsFromRun(run, data).filter((e) => "agent_id" in e && e.agent_id === id);
        const rounds = [...new Set(evs.filter((e) => e.type === "forecast").map((e) => (e as ForecastEvent).round))].sort((a, b) => a - b);
        return { run, evs, rounds };
      });
  }, [data, id]);
  if (!data) return null;
  const agent = data.agents.find((a) => a.id === id);
  if (!agent)
    return (
      <Page>
        <Empty title="Agent not found">There is no agent with id {id}.</Empty>
      </Page>
    );
  const model = data.config.models.find((m) => m.id === agent.model);
  const trades = history.flatMap((h) => h.evs.filter((e): e is TradeEvent => e.type === "trade"));
  const committed = trades.reduce((s, t) => s + t.cost, 0);
  const initial = data.config.market.initial_bankroll;

  return (
    <Page>
      <PageHeader
        kicker="Agent"
        title={
          <>
            <span className="font-mono text-engine">{shortModel(agent.model)}</span> <span className="text-muted">.</span> {personaName(data, agent.persona)}
          </>
        }
        intro={
          <div className="flex flex-wrap gap-2 text-xs">
            <Tag>{agent.model}</Tag>
            {model && <Tag>knowledge cutoff {model.knowledge_cutoff}</Tag>}
            {model && (
              <Tag>
                ${model.input_usd_per_mtok}/${model.output_usd_per_mtok} per M tokens
              </Tag>
            )}
          </div>
        }
      />
      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Cash credits" value={agent.bankroll.toFixed(1)} sub={`${agent.bankroll - initial >= 0 ? "+" : "−"}${Math.abs(agent.bankroll - initial).toFixed(1)} vs start`} />
        <Stat label="Reputation" value={agent.reputation.toFixed(3)} sub={data.track_record.n_resolved ? "from scored history" : "no resolved questions yet"} />
        <Stat label="Runs" value={history.length} sub={`${history.reduce((s, h) => s + h.rounds.length, 0)} forecasts`} />
        <Stat label="Trades" value={trades.length} sub={`${committed.toFixed(0)} credits committed`} />
      </div>
      {history.length === 0 ? (
        <Empty title="No forecasts yet">This agent has not taken part in a run.</Empty>
      ) : (
        <div className="space-y-6">
          {history.map(({ run, evs, rounds }) => {
            const q = data.questions.find((x) => x.id === run.question_id);
            const pos = run.positions.find((p) => p.agent_id === id);
            return (
              <Card key={run.id}>
                <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <Link to={questionPath(run.question_id)} className="text-sm font-semibold text-ink hover:underline">
                      {q?.text ?? run.question_id}
                    </Link>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                      <span>{utcStamp(run.started_at)}</span>
                      <Tag>{run.mode === "market_informed" ? "market-informed" : "independent"}</Tag>
                      {q?.resolution && <Tag tone="good">resolved {q.resolution.outcome ? "YES" : "NO"}</Tag>}
                      <Link to={runPath(run.id)} className="text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
                        run
                      </Link>
                    </div>
                  </div>
                  <div className="shrink-0 text-right font-mono text-xs text-ink-2">
                    <div>final market {pct(run.final_price)}</div>
                    {pos && (
                      <div className="text-muted">
                        {pos.yes_shares ? `${pos.yes_shares.toFixed(0)} YES ` : ""}
                        {pos.no_shares ? `${pos.no_shares.toFixed(0)} NO ` : ""}. cost {pos.cost_paid.toFixed(0)}
                        {pos.settled && pos.payout != null ? ` . paid ${pos.payout.toFixed(0)}` : ""}
                      </div>
                    )}
                  </div>
                </div>
                <div className="space-y-3">
                  {rounds.map((r) => (
                    <RoundCard
                      key={r}
                      round={r}
                      f={evs.find((e): e is ForecastEvent => e.type === "forecast" && e.round === r)}
                      trade={evs.filter((e): e is TradeEvent => e.type === "trade" && e.round === r)}
                      hold={evs.find((e): e is HoldEvent => e.type === "hold" && e.round === r)}
                    />
                  ))}
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </Page>
  );
}

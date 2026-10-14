import { useEffect, useMemo, useRef, useState } from "react";
import { TerminalView } from "../components/terminal/TerminalView";
import { BeliefHistogram, BeliefPaths } from "../components/charts/BeliefCharts";
import { Card, CardTitle, Empty, Page, PageHeader, Tag } from "../components/ui";
import { useData } from "../lib/data";
import { eventsFromRun, fold } from "../lib/runstate";
import { Link, questionPath, runPath, useTitle } from "../lib/router";
import { pct, usdCost, utcStamp } from "../lib/format";
import type { Run } from "../lib/types";

const statusTag = (r: Run) =>
  r.status === "completed" ? <Tag tone="good">complete</Tag> : r.status === "aborted_budget" ? <Tag tone="warn">budget cap</Tag> : <Tag tone="warn">stopped</Tag>;

export function RunsPage() {
  useTitle("Runs");
  const { data, live } = useData();
  const runs = useMemo(() => Object.values(data?.runs ?? {}).sort((a, b) => b.started_at.localeCompare(a.started_at)), [data]);
  const qText = (id: string) => data?.questions.find((q) => q.id === id)?.text ?? id;
  return (
    <Page>
      <PageHeader
        kicker="Runs"
        title="Every simulation, replayable"
        intro="Each run is its own market for one question: a blind round, then trading rounds. Forecasts and trades are stored append-only, so every run can be replayed exactly as it happened."
      />
      {live.status === "running" && live.runId && (
        <div className="mb-4 rounded-xl border border-engine/40 bg-engine/[0.06] px-4 py-3 text-sm text-ink-2">
          A run is in progress on this question: <span className="text-ink">{live.questionText}</span>.{" "}
          <Link to="/" className="text-engine underline underline-offset-2">
            Watch it in the terminal
          </Link>
        </div>
      )}
      {runs.length === 0 ? (
        <Empty title="No runs yet">Runs appear here once the first simulation finishes. Launch one from the terminal.</Empty>
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[880px] text-sm">
              <thead className="text-xs text-muted">
                <tr>
                  <th className="py-2 text-left font-medium">Question</th>
                  <th className="py-2 text-left font-medium">Started</th>
                  <th className="py-2 text-left font-medium">Status</th>
                  <th className="py-2 text-right font-medium">Agents</th>
                  <th className="py-2 text-right font-medium">Trades</th>
                  <th className="py-2 text-right font-medium">Market</th>
                  <th className="py-2 text-right font-medium">Blind avg</th>
                  <th className="py-2 text-right font-medium">Cost</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className="border-t border-line align-top text-ink-2 hover:bg-surface-2/40">
                    <td className="max-w-md py-2.5 pr-4">
                      <Link to={runPath(r.id)} className="text-ink hover:underline">
                        {qText(r.question_id)}
                      </Link>
                      <div className="mt-0.5 flex gap-1.5">
                        <Tag>{r.mode === "market_informed" ? "market-informed" : "independent"}</Tag>
                        <span className="font-mono text-[10.5px] text-muted">{r.id.slice(0, 10)}</span>
                      </div>
                    </td>
                    <td className="tnum whitespace-nowrap py-2.5 pr-4 text-xs">{utcStamp(r.started_at)}</td>
                    <td className="py-2.5 pr-4">{statusTag(r)}</td>
                    <td className="tnum py-2.5 text-right">{r.n_agents}</td>
                    <td className="tnum py-2.5 text-right">{r.trades.length}</td>
                    <td className="tnum py-2.5 text-right font-semibold text-ink">{pct(r.final_price)}</td>
                    <td className="tnum py-2.5 text-right">{pct(r.blind_average)}</td>
                    <td className="tnum py-2.5 text-right">{usdCost(r.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </Page>
  );
}

export function RunPage({ id }: { id: string }) {
  const { data, live } = useData();
  const run = data?.runs[id];
  useTitle(run ? "Run" : "Run not found");
  const events = useMemo(() => (data && run ? eventsFromRun(run, data) : []), [data, run]);
  const [shown, setShown] = useState<number | null>(null); // null = full run
  const timer = useRef<number | null>(null);

  useEffect(() => {
    setShown(null);
  }, [id]);
  useEffect(() => {
    if (shown == null || shown >= events.length) return;
    timer.current = window.setTimeout(() => setShown((n) => (n == null ? null : n + 1)), Math.max(20, 22000 / events.length));
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [shown, events.length]);

  const state = useMemo(() => fold(shown == null ? events : events.slice(0, shown)), [events, shown]);

  if (live.runId === id && live.status === "running")
    return (
      <Page>
        <p className="text-sm text-ink-2">
          This run is still in progress.{" "}
          <Link to="/" className="text-engine underline underline-offset-2">
            Watch it live in the terminal
          </Link>
          .
        </p>
      </Page>
    );
  if (!data) return null;
  if (!run)
    return (
      <Page>
        <Empty title="Run not found">There is no stored run with id {id}.</Empty>
      </Page>
    );
  const q = data.questions.find((x) => x.id === run.question_id);
  const playing = shown != null && shown < events.length;

  return (
    <Page wide>
      <PageHeader
        kicker={`Run ${run.id.slice(0, 12)}`}
        title={q?.text ?? run.question_id}
        intro={
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {statusTag(run)}
            <Tag>{run.mode === "market_informed" ? "market-informed" : "independent"}</Tag>
            <Tag>{run.provider}</Tag>
            <span className="text-muted">
              {utcStamp(run.started_at)} . {run.n_agents} agents . b {run.b.toLocaleString()} . {run.llm_calls} calls . {usdCost(run.cost_usd)}
            </span>
            {q && (
              <Link to={questionPath(q.id)} className="text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
                question
              </Link>
            )}
          </div>
        }
        right={
          <button
            onClick={() => setShown(playing ? null : 1)}
            className="shrink-0 rounded-lg border border-engine/60 bg-engine/10 px-4 py-2 text-xs font-semibold text-engine hover:bg-engine/20"
          >
            {playing ? "Skip to end" : "Replay run"}
          </button>
        }
      />
      {run.error && <p className="mb-4 rounded-lg border border-warn/40 px-3 py-2 text-xs text-warn">{run.error}</p>}
      <TerminalView s={state} />
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle note="hover a line to inspect an agent">Belief paths by round</CardTitle>
          <BeliefPaths run={run} />
        </Card>
        <Card>
          <CardTitle note="agents per 10% bucket">Did trading pull beliefs together?</CardTitle>
          <BeliefHistogram run={run} />
        </Card>
      </div>
      {run.failures.length > 0 && (
        <Card className="mt-4">
          <CardTitle note={`${run.failures.length} calls`}>Failed calls</CardTitle>
          <ul className="space-y-1 font-mono text-[11px] text-ink-2">
            {run.failures.map((f, i) => (
              <li key={i}>
                R{f.round} {f.agent_id}: {f.error}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </Page>
  );
}

import { useMemo, useState } from "react";
import StarBorder from "../components/reactbits/StarBorder";
import { Sparkline, VENUE_COLOR } from "../components/charts/VenueCharts";
import { Card, CardTitle, Empty, NotBuilt, Page, PageHeader, Tag } from "../components/ui";
import { source, useData } from "../lib/data";
import { Link, navigate, questionPath, runPath, useTitle } from "../lib/router";
import { compact, daysUntil, pct, shortModel, usd, usdCost, utcStamp } from "../lib/format";

export function QuestionsPage() {
  useTitle("Questions");
  const { data } = useData();
  const qs = useMemo(() => [...(data?.questions ?? [])].sort((a, b) => Number(!!a.resolution) - Number(!!b.resolution) || a.resolves_at.localeCompare(b.resolves_at)), [data]);
  return (
    <Page>
      <PageHeader
        kicker="Questions"
        title="Registered forward tests"
        intro="Questions are registered before they resolve and forecasts are stored append-only with timestamps, so the track record cannot be backfilled."
        right={
          <StarBorder as="button" onClick={() => navigate("/questions/new")} color="#3987e5" backgroundColor="#0e1117" textColor="#f0efec">
            Register a question
          </StarBorder>
        }
      />
      {qs.length === 0 ? (
        <Empty title="No questions registered">Register a binary question with clear resolution criteria and a future resolution date.</Empty>
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead className="text-xs text-muted">
                <tr>
                  <th className="py-2 text-left font-medium">Question</th>
                  <th className="py-2 text-left font-medium">Resolves</th>
                  <th className="py-2 text-right font-medium">Runs</th>
                  <th className="py-2 text-right font-medium">Latest engine price</th>
                  <th className="py-2 text-left font-medium pl-4">Venues</th>
                  <th className="py-2 text-left font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {qs.map((q) => {
                  const d = daysUntil(q.resolves_at);
                  const last = q.run_ids.length ? data!.runs[q.run_ids[q.run_ids.length - 1]] : null;
                  return (
                    <tr key={q.id} className="border-t border-line align-top text-ink-2 hover:bg-surface-2/40">
                      <td className="max-w-md py-3 pr-4">
                        <Link to={questionPath(q.id)} className="text-ink hover:underline">
                          {q.text}
                        </Link>
                        <div className="mt-0.5 font-mono text-[11px] text-muted">{q.id}</div>
                      </td>
                      <td className="tnum whitespace-nowrap py-3 pr-4">
                        {q.resolves_at}
                        <div className="text-[11px] text-muted">{d >= 0 ? `in ${d} days` : `${-d} days ago`}</div>
                      </td>
                      <td className="tnum py-3 text-right">{q.run_ids.length}</td>
                      <td className="tnum py-3 text-right font-semibold text-ink">{last ? pct(last.final_price) : <span className="font-normal text-muted">none</span>}</td>
                      <td className="py-3 pl-4">
                        <div className="flex flex-wrap gap-1">{q.external_refs.length ? q.external_refs.map((r) => <Tag key={r.market_id}>{r.source}</Tag>) : <span className="text-xs text-muted">none</span>}</div>
                      </td>
                      <td className="py-3">{q.resolution ? <Tag tone="good">resolved {q.resolution.outcome ? "YES" : "NO"}</Tag> : <Tag tone="engine">open</Tag>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </Page>
  );
}

export function NewQuestionPage() {
  useTitle("Register a question");
  const { data, refresh, status } = useData();
  const [text, setText] = useState("");
  const [criteria, setCriteria] = useState("");
  const [date, setDate] = useState("");
  const [context, setContext] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const leaky = date && data ? data.config.models.filter((m) => m.knowledge_cutoff > date).map((m) => shortModel(m.id)) : [];
  const tooSoon = date !== "" && daysUntil(date) <= 0;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { id } = await source.addQuestion({ text, resolution_criteria: criteria, resolves_at: date, context });
      await refresh();
      navigate(questionPath(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page>
      <PageHeader
        kicker="Register a question"
        title="A binary question the engine can forecast"
        intro="Write criteria a stranger could resolve without asking you anything: the source, the exact threshold, and what happens in edge cases (delays, cancellations, revisions)."
      />
      <form onSubmit={submit} className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        <Card className="space-y-4">
          <label className="block text-xs text-muted">
            Question
            <input required minLength={10} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} placeholder="Will US CPI YoY for October 2026 print above 3.0%?" className="field mt-1" />
          </label>
          <label className="block text-xs text-muted">
            Resolution criteria
            <textarea required minLength={10} rows={5} value={criteria} onChange={(e) => setCriteria(e.target.value)} placeholder="Resolves YES if the BLS headline CPI-U YoY figure for October 2026, as first published, is strictly above 3.0%. Resolves NO otherwise, including if the release is delayed past 2026-11-30." className="field mt-1" />
          </label>
          <label className="block text-xs text-muted">
            Context for agents (optional)
            <textarea rows={4} value={context} onChange={(e) => setContext(e.target.value)} placeholder="Recent prints, consensus estimates, relevant dates. Agents only know their training data plus what you put here." className="field mt-1" />
          </label>
        </Card>
        <Card className="space-y-4">
          <label className="block text-xs text-muted">
            Resolves on
            <input required type="date" value={date} onChange={(e) => setDate(e.target.value)} className="field mt-1" />
          </label>
          {tooSoon && <p className="text-xs text-critical">The resolution date must be in the future: the engine only forward-tests.</p>}
          {leaky.length > 0 && (
            <p className="text-xs leading-relaxed text-warn">
              These models have a knowledge cutoff after this date and will be excluded from its runs: {leaky.join(", ")}.
            </p>
          )}
          <p className="text-xs leading-relaxed text-muted">The id is derived from the question text. Questions cannot be edited once registered; a changed question needs a new id.</p>
          {error && <p className="rounded-lg border border-critical/40 bg-critical/[0.06] px-3 py-2 text-xs text-critical">{error}</p>}
          <button
            type="submit"
            disabled={busy || tooSoon || status !== "ready"}
            className="w-full rounded-lg border border-engine/60 bg-engine/15 py-2 text-sm font-semibold text-engine hover:bg-engine/25 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? "Registering..." : "Register question"}
          </button>
        </Card>
      </form>
    </Page>
  );
}

export function QuestionPage({ id }: { id: string }) {
  const { data, refresh, site } = useData();
  useTitle("Question");
  const [confirm, setConfirm] = useState<boolean | null>(null);
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  if (!data) return null;
  const q = data.questions.find((x) => x.id === id);
  if (!q)
    return (
      <Page>
        <Empty title="Question not found">There is no question with id {id}.</Empty>
      </Page>
    );
  const runs = q.run_ids.map((r) => data.runs[r]).filter(Boolean);
  const comps = data.comparisons.filter((c) => c.question_id === q.id);
  const leaky = data.config.models.filter((m) => m.knowledge_cutoff > q.resolves_at);
  const d = daysUntil(q.resolves_at);

  const resolve = async () => {
    if (confirm == null) return;
    setMsg(null);
    try {
      const r = await source.resolve(q.id, confirm, note);
      setMsg(`Resolved ${confirm ? "YES" : "NO"}: ${r.agents_settled} agent positions settled.`);
      setConfirm(null);
      await refresh();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <Page>
      <PageHeader
        kicker={q.id}
        title={q.text}
        intro={
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {q.resolution ? <Tag tone="good">resolved {q.resolution.outcome ? "YES" : "NO"}</Tag> : <Tag tone="engine">open</Tag>}
            <span className="text-muted">
              resolves {q.resolves_at} ({d >= 0 ? `in ${d} days` : `${-d} days ago`}) . registered {utcStamp(q.created_at)}
            </span>
          </div>
        }
        right={
          !q.resolution && d > 0 ? (
            <StarBorder as="button" onClick={() => navigate(`/?q=${encodeURIComponent(q.id)}`)} color="#3987e5" backgroundColor="#0e1117" textColor="#f0efec">
              Simulate in terminal
            </StarBorder>
          ) : undefined
        }
      />
      <div className="grid gap-4 lg:grid-cols-[1.3fr_1fr]">
        <div className="space-y-4">
          <Card>
            <CardTitle>Resolution criteria</CardTitle>
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-2">{q.resolution_criteria}</p>
            {q.context && (
              <>
                <h3 className="mt-5 mb-2 text-sm font-semibold">Context given to agents</h3>
                <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-2">{q.context}</p>
              </>
            )}
            {leaky.length > 0 && <p className="mt-4 text-xs text-warn">Excluded by the leakage rule (cutoff after resolution): {leaky.map((m) => shortModel(m.id)).join(", ")}.</p>}
          </Card>
          <Card>
            <CardTitle note={`${runs.length} runs`}>Runs</CardTitle>
            {runs.length === 0 ? (
              <p className="text-sm text-muted">Not simulated yet.</p>
            ) : (
              <ul className="divide-y divide-line">
                {runs.map((r) => (
                  <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                    <Link to={runPath(r.id)} className="text-ink hover:underline">
                      {utcStamp(r.started_at)}
                    </Link>
                    <span className="flex items-center gap-2 text-xs text-muted">
                      <Tag>{r.mode === "market_informed" ? "market-informed" : "independent"}</Tag>
                      market <span className="tnum font-semibold text-ink">{pct(r.final_price)}</span> . blind {pct(r.blind_average)} . {usdCost(r.cost_usd)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <div className="space-y-4">
          <Card>
            <CardTitle note="read-only public data">Linked venue markets</CardTitle>
            {q.external_refs.length === 0 ? (
              site === "engine" ? (
                <NotBuilt title="Linking from the web">
                  This question has no linked Polymarket or Kalshi market. Linking is done from the CLI for now, after comparing resolution criteria side by side:{" "}
                  <code className="font-mono text-xs">consensus-engine link-search "..." --question {q.id}</code>
                </NotBuilt>
              ) : (
                <p className="text-sm text-muted">No linked public markets for this question.</p>
              )
            ) : (
              <div className="space-y-3">
                {q.external_refs.map((ref) => {
                  const m = data.external_markets[`${ref.source}:${ref.market_id}`];
                  const vals = (m?.quotes ?? []).map((x) => x.p).filter((p): p is number => p != null);
                  const last = m?.quotes[m.quotes.length - 1];
                  return (
                    <div key={ref.market_id} className="rounded-xl border border-line bg-surface-2/50 p-3">
                      <div className="flex items-center gap-2">
                        <span className="inline-block h-[2px] w-3 rounded" style={{ background: VENUE_COLOR[ref.source] }} />
                        <span className="text-sm font-semibold">{ref.source === "polymarket" ? "Polymarket" : "Kalshi"}</span>
                        <span className="truncate font-mono text-[11px] text-muted">{ref.market_id}</span>
                        <span className="ml-auto text-lg font-semibold">{pct(last?.p)}</span>
                      </div>
                      <div className="mt-2 flex items-end justify-between gap-2">
                        <div className="text-xs text-muted">
                          {last?.liquidity_usd != null ? `liquidity ${usd(last.liquidity_usd)}` : last?.open_interest != null ? `open interest ${compact(last.open_interest)}` : "depth unknown"}
                          <br />
                          {vals.length} snapshots{last ? ` . last ${utcStamp(last.t)}` : ""}
                        </div>
                        <Sparkline values={vals} color={VENUE_COLOR[ref.source]} />
                      </div>
                      {m?.url && (
                        <a href={m.url} target="_blank" rel="noreferrer" className="mt-1 inline-block text-xs text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
                          view on {ref.source}
                        </a>
                      )}
                    </div>
                  );
                })}
                {comps
                  .filter((c) => c.externals.some((e) => e.flag))
                  .map((c) => (
                    <div key={c.run_id} className="space-y-1">
                      {c.externals
                        .filter((e) => e.flag)
                        .map((e) => (
                          <p key={e.market_id} className={`rounded-lg border px-2.5 py-1.5 text-xs ${e.depth === "deep" ? "border-critical/50 text-critical" : "border-warn/50 text-warn"}`}>
                            {c.mode === "market_informed" ? "Market-informed run" : "Independent run"} vs {e.source}: {e.flag}
                          </p>
                        ))}
                    </div>
                  ))}
              </div>
            )}
          </Card>
          {!q.resolution && (
            <Card>
              <CardTitle note="irreversible">Resolve</CardTitle>
              {runs.length === 0 ? (
                <p className="text-xs text-muted">A question needs at least one run before it can be resolved.</p>
              ) : d > 0 ? (
                <p className="text-xs text-muted">Resolves on {q.resolves_at}. Record the outcome once the criteria are met.</p>
              ) : null}
              {runs.length > 0 && (
                <div className="space-y-3">
                  <div className="flex gap-2">
                    {[true, false].map((o) => (
                      <button
                        key={String(o)}
                        onClick={() => setConfirm(o)}
                        className={`flex-1 rounded-lg border py-1.5 text-xs font-semibold ${confirm === o ? "border-engine bg-engine/15 text-ink" : "border-line text-ink-2 hover:text-ink"}`}
                      >
                        Outcome {o ? "YES" : "NO"}
                      </button>
                    ))}
                  </div>
                  {confirm != null && (
                    <>
                      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Source of the outcome (optional)" className="field text-xs" />
                      <p className="text-xs leading-relaxed text-warn">
                        This records {confirm ? "YES" : "NO"} permanently, settles every position into bankrolls, scores all agents and updates reputations. It cannot be undone.
                      </p>
                      <button onClick={resolve} className="w-full rounded-lg border border-critical/60 bg-critical/10 py-1.5 text-xs font-semibold text-critical hover:bg-critical/20">
                        Confirm: resolve {confirm ? "YES" : "NO"}
                      </button>
                    </>
                  )}
                  {msg && <p className="text-xs text-ink-2">{msg}</p>}
                </div>
              )}
            </Card>
          )}
        </div>
      </div>
    </Page>
  );
}

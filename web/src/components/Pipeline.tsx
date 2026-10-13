import type { EngineExport } from "../lib/types";
import { daysUntil, utcStamp } from "../lib/format";
import { Card, CardTitle, SampleWatermark, Section, Tag, Unavailable } from "./ui";

export function Pipeline({ data }: { data: EngineExport }) {
  return (
    <Section id="pipeline" kicker="06 / Question pipeline" title="Registered forward tests" intro="Questions are registered before they resolve and forecasts are stored append-only with timestamps, so the track record cannot be backfilled.">
      <Card>
        <CardTitle note={`${data.questions.length} questions`}>Questions</CardTitle>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-xs text-muted">
              <tr>
                <th className="py-2 text-left font-medium">Question</th>
                <th className="py-2 text-left font-medium">Resolves</th>
                <th className="py-2 text-left font-medium">Runs</th>
                <th className="py-2 text-left font-medium">Linked venues</th>
                <th className="py-2 text-left font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.questions.map((q) => {
                const d = daysUntil(q.resolves_at);
                return (
                  <tr key={q.id} className="border-t border-line align-top text-ink-2">
                    <td className="max-w-md py-3 pr-4">
                      <div className="text-ink">{q.text}</div>
                      <div className="mt-0.5 font-mono text-[11px] text-muted">{q.id}</div>
                    </td>
                    <td className="tnum py-3 pr-4 whitespace-nowrap">
                      {q.resolves_at}
                      <div className="text-[11px] text-muted">{d >= 0 ? `in ${d} days` : `${-d} days ago`}</div>
                    </td>
                    <td className="tnum py-3 pr-4">{q.run_ids.length}</td>
                    <td className="py-3 pr-4">
                      <div className="flex flex-wrap gap-1">
                        {q.external_refs.length ? q.external_refs.map((r) => <Tag key={r.market_id}>{r.source}</Tag>) : <span className="text-xs text-muted">none</span>}
                      </div>
                    </td>
                    <td className="py-3">{q.resolution ? <Tag tone="good">resolved {q.resolution.outcome ? "YES" : "NO"}</Tag> : <Tag tone="engine">open</Tag>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-muted">Snapshot exported {utcStamp(data.generated_at)} from {data.source_db}.</p>
      </Card>
    </Section>
  );
}

export function ApiAccess() {
  return (
    <Section id="api" kicker="07 / Client access" title="Submit questions, receive probabilities" intro="Firms submit binary questions and receive a probability, a reasoning summary and the running track record. End users never trade.">
      <Unavailable title="Client API and question submission" reason="The FastAPI layer, authentication and customer accounts are a later phase. The form is disabled and the response below is illustrative." />
      <div className="grid gap-4 lg:grid-cols-2">
        <SampleWatermark>
          <Card>
            <CardTitle note="disabled">New question</CardTitle>
            <form className="space-y-3" onSubmit={(e) => e.preventDefault()} aria-disabled="true">
              <Field label="Question" placeholder="Will US CPI YoY for October 2026 print above 3.0%?" />
              <Field label="Resolution criteria" placeholder="Resolves YES if the BLS headline CPI-U YoY for October 2026 is above 3.0%..." area />
              <div className="grid grid-cols-2 gap-3">
                <Field label="Resolves on" placeholder="2026-11-13" />
                <Field label="Rounds" placeholder="3" />
              </div>
              <button type="button" disabled className="w-full cursor-not-allowed rounded-lg border border-line bg-surface-2 py-2 text-sm text-muted">
                Submit for forecasting (unavailable)
              </button>
            </form>
          </Card>
        </SampleWatermark>
        <SampleWatermark>
          <Card>
            <CardTitle note="illustrative">POST /v1/questions response</CardTitle>
            <pre className="overflow-x-auto rounded-lg bg-page p-4 font-mono text-[12px] leading-relaxed text-ink-2">{`{
  "question_id": "us-cpi-oct-2026-above-3",
  "probability": 0.41,
  "blind_average": 0.44,
  "reputation_weighted": 0.42,
  "agents": 30,
  "rounds": 3,
  "summary": "Most agents anchor on the recent
    disinflation trend; contrarians cite
    shelter stickiness...",
  "external": { "kalshi": 0.39 },
  "leakage_excluded_models": [],
  "status": "registered"
}`}</pre>
          </Card>
        </SampleWatermark>
      </div>
    </Section>
  );
}

function Field({ label, placeholder, area }: { label: string; placeholder: string; area?: boolean }) {
  const cls = "mt-1 w-full cursor-not-allowed rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted placeholder:text-muted";
  return (
    <label className="block text-xs text-muted">
      {label}
      {area ? <textarea disabled rows={3} placeholder={placeholder} className={cls} /> : <input disabled placeholder={placeholder} className={cls} />}
    </label>
  );
}

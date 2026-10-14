import { Card, CardTitle, NotBuilt, Page, PageHeader } from "../components/ui";
import { useTitle } from "../lib/router";

const ENGINE_ENDPOINTS: [string, string][] = [
  ["GET /api/health", "readiness, whether a password is required, the active run"],
  ["GET /api/state", "questions, runs (forecasts, reasoning, trades), agents, venue quotes, track record"],
  ["POST /api/questions", "register a question"],
  ["POST /api/questions/{id}/resolve", "record the outcome; settles credits, scores, updates reputation"],
  ["POST /api/runs", "launch a run (one at a time, budget-capped)"],
  ["GET /api/runs/{id}/events", "live run events as NDJSON; ?after=<seq> resumes"],
  ["POST /api/runs/{id}/stop", "stop after in-flight calls; the partial run is saved"],
];

export function ApiPage() {
  useTitle("API");
  return (
    <Page>
      <PageHeader
        kicker="API"
        title="Submit questions, receive probabilities"
        intro="Firms submit binary questions and receive a probability, a reasoning summary and the running track record. End users never trade."
      />
      {__SITE__ === "engine" ? <EngineApi /> : <DemoApi />}
    </Page>
  );
}

function EngineApi() {
  return (
    <div className="space-y-4">
      <NotBuilt title="Client API for firms">
        Customer accounts, API keys and the public <span className="font-mono">/v1</span> endpoints are a later phase. What exists today is the engine server API that this site runs on, below. It is
        private to the operator and protected by the engine password when hosted.
      </NotBuilt>
      <Card>
        <CardTitle note="consensus-engine serve">Engine server endpoints (live)</CardTitle>
        <table className="w-full text-sm">
          <tbody>
            {ENGINE_ENDPOINTS.map(([ep, what]) => (
              <tr key={ep} className="border-t border-line first:border-t-0">
                <td className="whitespace-nowrap py-2 pr-4 font-mono text-xs text-ink">{ep}</td>
                <td className="py-2 text-xs text-ink-2">{what}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

// Demo build only: the planned client API, shown as if it were live.
function DemoApi() {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardTitle note="POST /v1/questions">Request</CardTitle>
        <pre className="overflow-x-auto rounded-lg bg-page p-4 font-mono text-[12px] leading-relaxed text-ink-2">{`curl https://api.consensus-engine.example/v1/questions \\
  -H "Authorization: Bearer $CE_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "text": "Will US CPI YoY for October 2026 print above 3.0%?",
    "resolution_criteria": "BLS headline CPI-U YoY, first print, strictly above 3.0%.",
    "resolves_at": "2026-11-13",
    "context": "September printed 2.9%; consensus for October is 3.0%."
  }'`}</pre>
      </Card>
      <Card>
        <CardTitle note="200 OK">Response</CardTitle>
        <pre className="overflow-x-auto rounded-lg bg-page p-4 font-mono text-[12px] leading-relaxed text-ink-2">{`{
  "question_id": "us-cpi-oct-2026-above-3",
  "status": "forecast",
  "probability": 0.41,
  "blind_average": 0.44,
  "reputation_weighted": 0.42,
  "agents": 30,
  "rounds": 3,
  "summary": "Most agents anchor on the recent disinflation
    trend; contrarians cite shelter stickiness and a
    tight threshold.",
  "external": { "kalshi": 0.39 },
  "leakage_excluded_models": [],
  "track_record": { "resolved": 8, "brier": 0.168 }
}`}</pre>
      </Card>
      <Card className="lg:col-span-2">
        <CardTitle>Endpoints</CardTitle>
        <table className="w-full text-sm">
          <tbody>
            {[
              ["POST /v1/questions", "submit a question; returns a forecast once the run completes (webhook or poll)"],
              ["GET /v1/questions/{id}", "latest probability, consensus readings, reasoning summary, venue comparison"],
              ["GET /v1/questions/{id}/history", "every run with timestamps, for audit"],
              ["GET /v1/track-record", "Brier, log loss and calibration against baselines, with sample sizes"],
            ].map(([ep, what]) => (
              <tr key={ep} className="border-t border-line first:border-t-0">
                <td className="whitespace-nowrap py-2 pr-4 font-mono text-xs text-ink">{ep}</td>
                <td className="py-2 text-xs text-ink-2">{what}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

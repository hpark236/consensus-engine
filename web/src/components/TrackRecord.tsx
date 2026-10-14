import type { EngineExport } from "../lib/types";
import { useTitle } from "../lib/router";
import { Reliability } from "./charts/VenueCharts";
import { Card, CardTitle, Empty, NotBuilt, Page, PageHeader } from "./ui";

const SOURCES: { key: string; label: string; color?: string; baseline?: boolean }[] = [
  { key: "market", label: "Engine market price", color: "var(--color-engine)" },
  { key: "reputation_weighted", label: "Reputation-weighted average" },
  { key: "blind_average", label: "Blind round-0 average" },
  { key: "model_average", label: "Unweighted model average (baseline)", baseline: true },
  { key: "single_model", label: "Single strong model (baseline)", baseline: true },
];

const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : NaN);

export function TrackRecordPage({ data }: { data: EngineExport }) {
  useTitle("Track record");
  const tr = data.track_record;
  const present = new Set(tr.run_scores.map((r) => r.source));
  const missingBaselines = SOURCES.filter((s) => s.baseline && !present.has(s.key));
  const calib = (key: string) =>
    (tr.calibration[key] ?? []).filter((b) => b.count > 0 && b.mean_p != null && b.observed_freq != null).map((b) => ({ p: b.mean_p as number, freq: b.observed_freq as number, n: b.count }));
  const venues = (["polymarket", "kalshi"] as const).map((v) => ({ v, rows: tr.external_scores.filter((r) => r.source === v) })).filter((x) => x.rows.length);

  return (
    <Page>
      <PageHeader
        kicker="Track record"
        title="Calibrated against cheap baselines"
        intro="The business case: engine probabilities must beat a single strong model, a simple average of models, and the public market price where one exists, on Brier score, log loss and calibration, with sample sizes shown."
      />
      {tr.n_resolved === 0 ? (
        <div className="space-y-3">
          <Empty title="No resolved questions yet">
            Scores exist only once a forecast question resolves. When one does, this page fills from stored scores: each run's market price, reputation-weighted and blind averages, and each linked
            venue's quote closest to the forecast time. Nothing here is estimated or backfilled.
          </Empty>
          {missingBaselines.length > 0 && (
            <NotBuilt title="Model baselines">
              The single-strong-model and unweighted-model-average baselines need their own runs and are not built yet. Until then the engine is compared with its blind average and with Polymarket and
              Kalshi.
            </NotBuilt>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
            <Card>
              <CardTitle note={`${tr.n_resolved} resolved questions`}>Reliability</CardTitle>
              {calib("market").length ? (
                <Reliability
                  series={[
                    { label: "Engine market price", color: "var(--color-engine)", points: calib("market") },
                    ...(calib("blind_average").length ? [{ label: "Blind average", color: "var(--color-poly)", points: calib("blind_average") }] : []),
                  ]}
                />
              ) : (
                <p className="text-sm text-muted">Not enough scored forecasts for a reliability diagram.</p>
              )}
            </Card>
            <Card>
              <CardTitle note="lower is better">Scores by method</CardTitle>
              <table className="w-full text-sm">
                <thead className="text-xs text-muted">
                  <tr>
                    <th className="py-2 text-left font-medium">Method</th>
                    <th className="py-2 text-right font-medium">Brier</th>
                    <th className="py-2 text-right font-medium">Log loss</th>
                    <th className="py-2 text-right font-medium">n</th>
                  </tr>
                </thead>
                <tbody>
                  {SOURCES.filter((s) => present.has(s.key)).map((s) => {
                    const rs = tr.run_scores.filter((r) => r.source === s.key);
                    return (
                      <tr key={s.key} className="border-t border-line text-ink-2">
                        <td className={`py-2 ${s.key === "market" ? "font-semibold text-ink" : ""}`}>{s.label}</td>
                        <td className="tnum py-2 text-right font-mono">{avg(rs.map((r) => r.brier)).toFixed(3)}</td>
                        <td className="tnum py-2 text-right font-mono">{avg(rs.map((r) => r.log_loss)).toFixed(3)}</td>
                        <td className="tnum py-2 text-right">{rs.length}</td>
                      </tr>
                    );
                  })}
                  {venues.map(({ v, rows }) => (
                    <tr key={v} className="border-t border-line text-ink-2">
                      <td className="py-2">{v === "polymarket" ? "Polymarket" : "Kalshi"} quote at forecast time</td>
                      <td className="tnum py-2 text-right font-mono">{avg(rows.map((r) => r.brier)).toFixed(3)}</td>
                      <td className="tnum py-2 text-right font-mono">{avg(rows.map((r) => r.log_loss)).toFixed(3)}</td>
                      <td className="tnum py-2 text-right">{rows.length}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-3 text-xs leading-relaxed text-muted">
                Sample sizes are small until many questions resolve; differences under a few hundredths of a Brier point are noise at this n. Leakage-flagged forecasts never count toward reputation.
              </p>
            </Card>
          </div>
          {missingBaselines.length > 0 && (
            <NotBuilt title="Model baselines">
              {missingBaselines.map((s) => s.label.replace(" (baseline)", "")).join(" and ")} are not built yet, so they are missing from the table above.
            </NotBuilt>
          )}
          <Card>
            <CardTitle note="one row per scored run source">Resolved forecasts</CardTitle>
            <div className="max-h-96 overflow-auto">
              <table className="w-full min-w-[620px] text-xs">
                <thead className="sticky top-0 bg-surface text-muted">
                  <tr>
                    <th className="py-2 text-left font-medium">Question</th>
                    <th className="py-2 text-left font-medium">Source</th>
                    <th className="py-2 text-right font-medium">p</th>
                    <th className="py-2 text-right font-medium">Outcome</th>
                    <th className="py-2 text-right font-medium">Brier</th>
                  </tr>
                </thead>
                <tbody>
                  {tr.run_scores
                    .filter((r) => r.source === "market")
                    .map((r, i) => (
                      <tr key={i} className="border-t border-line text-ink-2">
                        <td className="py-1.5 pr-3">{data.questions.find((q) => q.id === r.question_id)?.text ?? r.question_id}</td>
                        <td className="py-1.5">{r.mode === "market_informed" ? "market-informed" : "independent"}</td>
                        <td className="tnum py-1.5 text-right">{r.p.toFixed(3)}</td>
                        <td className="py-1.5 text-right">{r.outcome ? "YES" : "NO"}</td>
                        <td className="tnum py-1.5 text-right">{r.brier.toFixed(3)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}
    </Page>
  );
}

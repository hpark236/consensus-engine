import type { EngineExport } from "../lib/types";
import { Reliability } from "./charts/VenueCharts";
import { Card, CardTitle, SampleWatermark, Section, Unavailable } from "./ui";

// Illustrative filler only. Shown solely while no question has resolved.
const SAMPLE_ENGINE = [
  { p: 0.08, freq: 0.06, n: 9 },
  { p: 0.25, freq: 0.22, n: 14 },
  { p: 0.45, freq: 0.48, n: 18 },
  { p: 0.64, freq: 0.6, n: 16 },
  { p: 0.86, freq: 0.83, n: 11 },
];
const SAMPLE_POLY = [
  { p: 0.1, freq: 0.14, n: 8 },
  { p: 0.27, freq: 0.31, n: 12 },
  { p: 0.5, freq: 0.46, n: 15 },
  { p: 0.7, freq: 0.62, n: 13 },
  { p: 0.88, freq: 0.79, n: 9 },
];
const SAMPLE_TABLE = [
  ["Engine market price", "0.168", "0.512", "n=68"],
  ["Reputation-weighted average", "0.171", "0.519", "n=68"],
  ["Unweighted model average", "0.184", "0.547", "n=68"],
  ["Single strong model", "0.203", "0.601", "n=68"],
  ["Polymarket price (where listed)", "0.176", "0.530", "n=41"],
];

export function TrackRecord({ data }: { data: EngineExport }) {
  const resolved = data.track_record.n_resolved;
  return (
    <Section
      id="track-record"
      kicker="05 / Track record"
      title="Calibrated against cheap baselines"
      intro="The business case: engine probabilities must beat a single strong model, a simple average of models, and the public market price where one exists, on Brier score, log loss and calibration, with sample sizes shown."
    >
      {resolved === 0 ? (
        <>
          <Unavailable
            title="Track record and calibration"
            reason="No forecast question has resolved yet, so there are no real scores. The single-model and unweighted-average baselines and the leakage-aware backtest harness are also not built yet."
          />
          <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
            <SampleWatermark>
              <Card>
                <CardTitle note="sample data">Reliability diagram</CardTitle>
                <Reliability
                  series={[
                    { label: "Engine (sample)", color: "var(--color-engine)", points: SAMPLE_ENGINE },
                    { label: "Polymarket (sample)", color: "var(--color-poly)", points: SAMPLE_POLY },
                  ]}
                />
              </Card>
            </SampleWatermark>
            <SampleWatermark>
              <Card>
                <CardTitle note="sample data, lower is better">Engine vs baselines</CardTitle>
                <table className="w-full text-sm">
                  <thead className="text-xs text-muted">
                    <tr>
                      <th className="py-2 text-left font-medium">Method</th>
                      <th className="py-2 text-right font-medium">Brier</th>
                      <th className="py-2 text-right font-medium">Log loss</th>
                      <th className="py-2 text-right font-medium">Sample</th>
                    </tr>
                  </thead>
                  <tbody>
                    {SAMPLE_TABLE.map((r) => (
                      <tr key={r[0]} className="border-t border-line text-ink-2">
                        <td className="py-2">{r[0]}</td>
                        <td className="tnum py-2 text-right font-mono">{r[1]}</td>
                        <td className="tnum py-2 text-right font-mono">{r[2]}</td>
                        <td className="tnum py-2 text-right text-muted">{r[3]}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="mt-4 text-xs leading-relaxed text-muted">
                  When real questions resolve, this table is computed from stored scores: each run's market price, reputation-weighted and blind averages, plus each linked venue's quote closest to the
                  forecast time. Questions resolved before a model's knowledge cutoff are excluded from that model's scores.
                </p>
              </Card>
            </SampleWatermark>
          </div>
        </>
      ) : (
        <RealTrackRecord data={data} />
      )}
    </Section>
  );
}

function RealTrackRecord({ data }: { data: EngineExport }) {
  const by = (source: string) => data.track_record.run_scores.filter((r) => r.source === source);
  const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : NaN);
  const rows = [
    ["Engine market price", by("market")],
    ["Reputation-weighted average", by("reputation_weighted")],
    ["Blind round-0 average", by("blind_average")],
  ] as const;
  const ext = data.track_record.external_scores;
  return (
    <Card>
      <CardTitle note={`${data.track_record.n_resolved} resolved questions`}>Scores so far</CardTitle>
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
          {rows.map(([label, rs]) => (
            <tr key={label} className="border-t border-line text-ink-2">
              <td className="py-2">{label}</td>
              <td className="tnum py-2 text-right font-mono">{avg(rs.map((r) => r.brier)).toFixed(3)}</td>
              <td className="tnum py-2 text-right font-mono">{avg(rs.map((r) => r.log_loss)).toFixed(3)}</td>
              <td className="tnum py-2 text-right">{rs.length}</td>
            </tr>
          ))}
          {(["polymarket", "kalshi"] as const).map((v) => {
            const rs = ext.filter((r) => r.source === v);
            return rs.length ? (
              <tr key={v} className="border-t border-line text-ink-2">
                <td className="py-2">{v === "polymarket" ? "Polymarket" : "Kalshi"} quote at forecast time</td>
                <td className="tnum py-2 text-right font-mono">{avg(rs.map((r) => r.brier)).toFixed(3)}</td>
                <td className="tnum py-2 text-right font-mono">{avg(rs.map((r) => r.log_loss)).toFixed(3)}</td>
                <td className="tnum py-2 text-right">{rs.length}</td>
              </tr>
            ) : null;
          })}
        </tbody>
      </table>
    </Card>
  );
}

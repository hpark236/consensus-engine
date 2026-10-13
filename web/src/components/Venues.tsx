import type { EngineExport } from "../lib/types";
import { compact, pct, signed, usd, utcStamp } from "../lib/format";
import { DotPlot, Sparkline, VENUE_COLOR, type DotRow } from "./charts/VenueCharts";
import { Card, CardTitle, Section, Tag, Unavailable } from "./ui";

export function Venues({ data }: { data: EngineExport }) {
  const comps = data.comparisons.filter((c) => c.externals.length);
  const q = (id: string) => data.questions.find((x) => x.id === id);
  const md = data.config.marketdata;

  const rows: DotRow[] = comps.map((c) => ({
    key: `${c.question_id}-${c.mode}`,
    label: (() => {
      const t = q(c.question_id)?.text ?? c.question_id;
      return t.length > 78 ? `${t.slice(0, 76).trimEnd()}...` : t;
    })(),
    sublabel: c.mode === "market_informed" ? "(market-informed run)" : "(independent run)",
    engine: c.engine_price,
    blind: c.blind_average,
    venues: c.externals.map((e) => ({ source: e.source, p: e.probability })),
  }));

  return (
    <Section
      id="venues"
      kicker="04 / Cross-venue"
      title="Engine vs Polymarket vs Kalshi"
      intro={
        <>
          Read-only public prices, linked only after the resolution criteria were compared side by side. Divergence from a thin market (under {usd(md.deep_liquidity_usd)} liquidity or{" "}
          {compact(md.deep_open_interest)} contracts open interest) is flagged as a possible edge; divergence from a deep market means the engine is more likely wrong. Agents never see these prices unless a
          run is explicitly market-informed.
        </>
      }
    >
      {comps.length === 0 ? (
        <Unavailable title="No linked public markets" reason="Link a question with link-search to see cross-venue comparisons here." filler={false} />
      ) : (
        <>
          <Card>
            <CardTitle note={`flag threshold ${Math.round(md.divergence_flag * 100)} pts`}>Probability by source</CardTitle>
            <DotPlot rows={rows} />
          </Card>

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            {comps.map((c) => (
              <Card key={`${c.question_id}-${c.mode}`}>
                <CardTitle note={c.mode === "market_informed" ? "market-informed" : "independent"}>{q(c.question_id)?.text}</CardTitle>
                <div className="space-y-3">
                  {c.externals.map((e) => {
                    const hist = data.external_markets[`${e.source}:${e.market_id}`];
                    const values = (hist?.quotes ?? []).map((x) => x.p).filter((p): p is number => p != null);
                    return (
                      <div key={e.market_id} className="rounded-xl border border-line bg-surface-2/50 p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-2">
                            <span className="inline-block h-[2px] w-3 rounded" style={{ background: VENUE_COLOR[e.source] }} />
                            <span className="text-sm font-semibold text-ink">{e.source === "polymarket" ? "Polymarket" : "Kalshi"}</span>
                            <span className="truncate font-mono text-[11px] text-muted">{e.market_id}</span>
                          </div>
                          <div className="flex gap-1.5">
                            <Tag tone={e.depth === "deep" ? "engine" : e.depth === "thin" ? "warn" : "muted"}>{e.depth}</Tag>
                            {e.stale && <Tag tone="critical">stale</Tag>}
                          </div>
                        </div>
                        <div className="mt-3 grid grid-cols-[auto_auto_1fr] items-center gap-x-5 gap-y-1 text-xs">
                          <div>
                            <div className="text-muted">price</div>
                            <div className="text-xl font-semibold text-ink">{pct(e.probability)}</div>
                          </div>
                          <div>
                            <div className="text-muted">engine minus venue</div>
                            <div className="tnum text-base text-ink">{signed(e.divergence)}</div>
                          </div>
                          <div className="justify-self-end text-right">
                            <Sparkline values={values} color={VENUE_COLOR[e.source]} />
                            <div className="text-[10px] text-muted">{values.length} snapshots</div>
                          </div>
                        </div>
                        <div className="mt-2 text-xs text-muted">
                          {e.liquidity_usd != null ? `liquidity ${usd(e.liquidity_usd)}` : e.open_interest != null ? `open interest ${compact(e.open_interest)} contracts` : "depth unknown"}
                          {e.quote_at && ` . quoted ${utcStamp(e.quote_at)}`}
                          {hist?.url && (
                            <>
                              {" . "}
                              <a href={hist.url} target="_blank" rel="noreferrer" className="text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
                                source
                              </a>
                            </>
                          )}
                        </div>
                        {e.flag && (
                          <div className={`mt-2 rounded-lg border px-2.5 py-1.5 text-xs ${e.depth === "deep" ? "border-critical/50 text-critical" : "border-warn/50 text-warn"}`}>
                            <span className="font-semibold">Flag:</span> {e.flag}
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {c.venue_divergence != null && (
                    <div className="text-xs text-muted">
                      Polymarket minus Kalshi: <span className="tnum text-ink-2">{signed(c.venue_divergence)}</span>
                    </div>
                  )}
                </div>
              </Card>
            ))}
          </div>
        </>
      )}
    </Section>
  );
}

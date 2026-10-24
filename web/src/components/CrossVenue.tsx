import { useCallback, useEffect, useMemo, useState } from "react";
import CountUp from "./reactbits/CountUp";
import { source } from "../lib/data";
import { compact, utcStamp } from "../lib/format";
import type { XVenueEvent, XVenueOutcome, XVenueReport } from "../lib/types";
import { Legend, TipRow, Tooltip, scale, useWidth } from "./charts/primitives";
import { VENUE_COLOR } from "./charts/VenueCharts";
import { Card, CardTitle, Empty, Section, Stat, Tag } from "./ui";

const GROUPS: Record<string, string> = {
  "us-senate": "Senate",
  "us-governor": "Governor",
  "us-control": "Congress",
  fed: "Fed",
  sports: "Sports",
  "2028": "2028",
  world: "World",
  culture: "Culture",
};
const POLL_MS = 60_000;

type Row = XVenueOutcome & { event: XVenueEvent; avg: number };

const pp = (x: number | null | undefined, digits = 1) => (x == null ? "n/a" : `${x > 0 ? "+" : ""}${(x * 100).toFixed(digits)}pp`);
/** Price in cents: whole cents unless the venue quotes a sub-cent tick (0.522 -> 52.2). */
const px = (x: number | null | undefined) => {
  if (x == null) return " - ";
  const c = x * 100;
  return Math.abs(c - Math.round(c)) > 0.05 ? c.toFixed(1) : String(Math.round(c));
};
const material = (r: Row) => !!r.edge && r.edge.net > 0 && (r.edge.annualized ?? 0) >= 0.05 && (r.edge.profit_usd ?? 0) >= 10;

export function CrossVenue() {
  const [report, setReport] = useState<XVenueReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (refresh = false) => {
    setBusy(true);
    try {
      setReport(await source.xvenue(refresh));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    load();
    if (source.kind === "demo") return;
    const t = window.setInterval(() => document.visibilityState === "visible" && load(), POLL_MS);
    return () => window.clearInterval(t);
  }, [load]);

  const rows = useMemo<Row[]>(
    () =>
      (report?.events ?? []).flatMap((event) =>
        event.outcomes.filter((o) => o.gap != null).map((o) => ({ ...o, event, avg: ((o.kalshi.mid ?? 0) + (o.polymarket.mid ?? 0)) / 2 })),
      ),
    [report],
  );

  return (
    <Section
      id="xvenue"
      kicker={report?.recorded ? "Cross-venue . recorded snapshot" : "Cross-venue . live"}
      title="Polymarket vs Kalshi"
      intro={
        <>
          The same events, priced by two different order books. Every pair below was matched by hand: same event, same outcomes, resolution rules compared side by side. A gap the two venues sustain
          tells you how precisely &quot;the market&quot; knows a probability, which is the floor for judging any forecaster against it. Read-only public data. Nothing here places an order.
        </>
      }
      right={
        report && (
          <div className="flex flex-col items-start gap-1.5 lg:items-end">
            <span className="font-mono text-[11px] text-muted">
              {report.recorded ? "recorded" : "observed"} {utcStamp(report.observed_at)}
            </span>
            {!report.recorded && (
              <button onClick={() => load(true)} disabled={busy} className="rounded-lg border border-line px-3 py-1.5 text-xs text-ink-2 hover:border-engine/60 hover:text-ink disabled:opacity-60">
                {busy ? "Fetching both venues..." : "Refresh now"}
              </button>
            )}
          </div>
        )
      }
    >
      {report?.recorded && (
        <p className="-mt-4 mb-6 text-xs text-warn">
          Demo build: these are real Polymarket and Kalshi prices, recorded on {utcStamp(report.observed_at)}. The live engine site fetches them fresh.
        </p>
      )}
      {error && !report ? (
        <Empty title="Venue prices not available">{error}</Empty>
      ) : !report ? (
        <p className="font-mono text-sm text-muted">Fetching every event pair from both venues...</p>
      ) : (
        <Body report={report} rows={rows} />
      )}
    </Section>
  );
}

function Body({ report, rows }: { report: XVenueReport; rows: Row[] }) {
  const s = report.summary;
  const failed = report.events.filter((e) => e.error);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Outcomes compared" value={<CountUp to={s.outcomes_compared} duration={0.8} />} sub={`${s.events - s.events_failed} events on both venues`} />
        <Stat
          label="Median gap"
          value={
            <>
              <CountUp to={(s.median_abs_gap ?? 0) * 100} decimals={2} duration={0.8} />
              <span className="text-base text-muted">pp</span>
            </>
          }
          sub={`p90 ${pp(s.p90_abs_gap)} . max ${pp(s.max_abs_gap)}`.replace(/\+/g, "")}
        />
        <Stat label="Crossed after fees" value={<CountUp to={s.crossed_after_fees} duration={0.8} />} sub={`of ${s.crossed_gross} crossed books, $${compact(s.executable_profit_usd)} at current depth`} />
        <Stat
          label="Worth the capital"
          value={<CountUp to={s.crossed_material} duration={0.8} />}
          accent="var(--color-engine)"
          sub={`at least 5%/yr and $10: $${compact(s.material_profit_usd)} in total`}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Card>
          <CardTitle note="hover a dot">Gap by price level</CardTitle>
          <GapScatter rows={rows} />
        </Card>
        <Card>
          <CardTitle note="Polymarket minus Kalshi">Average gap by price band</CardTitle>
          <BandBars bands={s.mean_gap_by_price} />
          <p className="mt-4 text-xs leading-relaxed text-ink-2">{bandReading(s.mean_gap_by_price)}</p>
        </Card>
      </div>

      <Card>
        <CardTitle note={`Kalshi taker fee ${report.kalshi_fee_rate} x P x (1-P); Polymarket ${report.polymarket_fee_rate ? `${report.polymarket_fee_rate} x P x (1-P)` : "no fee on these markets"}`}>
          Where the books cross
        </CardTitle>
        <p className="mb-4 max-w-4xl text-xs leading-relaxed text-ink-2">
          A cross is when one venue&apos;s best bid is above the other&apos;s best ask: buying YES on the cheap venue and NO on the rich one pays 1 per contract whichever way it resolves, if the two
          markets resolve identically. Most crosses are a fraction of a cent on contracts that settle in 2027 or 2028, so the capital tied up earns less than a savings account. That is the market
          working: gaps persist exactly up to the cost of carrying them.
        </p>
        <OutcomeTable rows={rows} />
      </Card>

      {failed.length > 0 && (
        <p className="text-xs text-warn">
          {failed.length} pair{failed.length > 1 ? "s" : ""} failed to load: {failed.map((e) => `${e.id} (${e.error})`).join("; ")}
        </p>
      )}
      <p className="text-xs leading-relaxed text-muted">
        Prices are YES probabilities: midpoint of the best bid and ask, Polymarket from its CLOB order book, Kalshi from its event listing. Executable size walks both books level by level while the
        edge after fees stays positive. Annual return divides the edge by the capital tied up until the later of the two scheduled settlement dates; it ignores transfer costs, margin and rule
        differences. The pair list is config/crossvenue.yaml.
      </p>
    </div>
  );
}

function bandReading(bands: XVenueReport["summary"]["mean_gap_by_price"]) {
  const avg = (bs: typeof bands) => {
    const n = bs.reduce((a, b) => a + b.n, 0);
    return n ? bs.reduce((a, b) => a + (b.mean_gap ?? 0) * b.n, 0) / n : 0;
  };
  const low = avg(bands.filter((b) => b.hi <= 0.2));
  const high = avg(bands.filter((b) => b.lo >= 0.8));
  const tick = "Part of it is mechanical: a one-cent tick puts a floor under a 0.5% longshot. Part is the favourite-longshot bias showing up more on one venue.";
  if (low < 0 && high > 0) return `Kalshi prices longshots higher and favourites lower than Polymarket, so its book is pulled toward 50%. ${tick}`;
  if (low > 0 && high < 0) return `Polymarket prices longshots higher and favourites lower than Kalshi, so its book is pulled toward 50%. ${tick}`;
  return "No consistent pattern by price level in this snapshot.";
}

// ------------------------------------------------------------------------- charts

const logit = (p: number) => Math.log(p / (1 - p));
const clampP = (p: number) => Math.min(0.995, Math.max(0.005, p));

function GapScatter({ rows }: { rows: Row[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<Row | null>(null);
  const height = 300;
  const pad = { l: 44, r: 12, t: 12, b: 30 };
  const raw = Math.max(0.02, ...rows.map((r) => Math.abs(r.gap ?? 0)));
  const step = raw <= 0.04 ? 0.01 : raw <= 0.08 ? 0.02 : 0.05;
  const lim = Math.ceil((raw * 1.05) / step) * step;
  const x = (p: number) => scale(logit(0.005), logit(0.995), pad.l, width - pad.r)(logit(clampP(p)));
  const y = scale(-lim, lim, height - pad.b, pad.t);
  const xt = [0.01, 0.05, 0.2, 0.5, 0.8, 0.95, 0.99];
  const yt = Array.from({ length: Math.round((2 * lim) / step) + 1 }, (_, i) => Math.round((-lim + i * step) * 1000) / 1000);
  const ordered = [...rows].sort((a, b) => Number(!!a.edge && a.edge.net > 0) - Number(!!b.edge && b.edge.net > 0));

  return (
    <div>
      <div ref={ref} className="relative" onMouseLeave={() => setHover(null)}>
        <svg width={width} height={height} className="block" role="img" aria-label="Price gap between Polymarket and Kalshi by price level">
          {yt.map((v) => (
            <g key={v}>
              <line x1={pad.l} x2={width - pad.r} y1={y(v)} y2={y(v)} stroke={v === 0 ? "var(--color-axis)" : "var(--color-grid)"} />
              <text x={pad.l - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--color-muted)">
                {v === 0 ? "0pp" : `${v > 0 ? "+" : ""}${Math.round(v * 100)}`}
              </text>
            </g>
          ))}
          {xt.map((t) => (
            <text key={t} x={x(t)} y={height - 10} textAnchor="middle" fontSize={11} fill="var(--color-muted)">
              {Math.round(t * 100)}%
            </text>
          ))}
          <text x={pad.l + 4} y={pad.t + 10} fontSize={10.5} fill="var(--color-muted)">
            Polymarket higher
          </text>
          <text x={pad.l + 4} y={height - pad.b - 6} fontSize={10.5} fill="var(--color-muted)">
            Kalshi higher
          </text>
          {ordered.map((r) => {
            const crossed = !!r.edge && r.edge.net > 0;
            const big = material(r);
            return (
              <g key={`${r.event.id}:${r.kalshi.market_id}`}>
                <circle
                  cx={x(r.avg)}
                  cy={y(r.gap ?? 0)}
                  r={big ? 6 : 4}
                  fill={crossed ? "var(--color-engine)" : "var(--color-ink-2)"}
                  fillOpacity={crossed ? 0.9 : 0.45}
                  stroke={big ? "var(--color-ink)" : "var(--color-surface)"}
                  strokeWidth={big ? 2 : 1.5}
                />
                <circle cx={x(r.avg)} cy={y(r.gap ?? 0)} r={10} fill="transparent" onMouseEnter={() => setHover(r)} />
              </g>
            );
          })}
        </svg>
        {hover && (
          <Tooltip x={x(hover.avg)} y={y(hover.gap ?? 0)} width={width}>
            <div className="mb-1 max-w-[220px] font-semibold text-ink">{hover.label}</div>
            <div className="mb-1 max-w-[220px] text-[11px] text-muted">{hover.event.title}</div>
            <TipRow color={VENUE_COLOR.kalshi} value={`${px(hover.kalshi.bid)}/${px(hover.kalshi.ask)}`} label="Kalshi bid/ask" />
            <TipRow color={VENUE_COLOR.polymarket} value={`${px(hover.polymarket.bid)}/${px(hover.polymarket.ask)}`} label="Polymarket bid/ask" />
            <div className="mt-1 text-ink-2">gap {pp(hover.gap, 2)}</div>
            {hover.edge && hover.edge.net > 0 && <div className="text-ink-2">{edgeText(hover)}</div>}
          </Tooltip>
        )}
      </div>
      <div className="mt-2">
        <Legend
          items={[
            { label: "outcome", color: "var(--color-ink-2)", kind: "dot" },
            { label: "books crossed after fees", color: "var(--color-engine)", kind: "dot" },
            { label: "at least 5%/yr and $10", color: "var(--color-ink)", kind: "ring" },
          ]}
        />
      </div>
    </div>
  );
}

function BandBars({ bands }: { bands: XVenueReport["summary"]["mean_gap_by_price"] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const used = bands.filter((b) => b.n > 0);
  const lim = Math.max(0.005, ...used.map((b) => Math.abs(b.mean_gap ?? 0))) * 1.25;
  const rowH = 30;
  const labelW = 74;
  const height = used.length * rowH + 4;
  const x = scale(-lim, lim, labelW + 70, width - 96);
  return (
    <div ref={ref}>
      <svg width={width} height={height} className="block" role="img" aria-label="Average gap by price band">
        <line x1={x(0)} x2={x(0)} y1={0} y2={height} stroke="var(--color-axis)" />
        {used.map((b, i) => {
          const g = b.mean_gap ?? 0;
          const y0 = i * rowH + 6;
          const x0 = Math.min(x(0), x(g));
          const w = Math.max(2, Math.abs(x(g) - x(0)));
          return (
            <g key={b.lo}>
              <text x={0} y={y0 + 13} fontSize={11} fill="var(--color-ink-2)">
                {Math.round(b.lo * 100)}-{Math.round(b.hi * 100)}%
              </text>
              <rect x={x0} y={y0} width={w} height={18} rx={4} fill={g >= 0 ? VENUE_COLOR.polymarket : VENUE_COLOR.kalshi} />
              <text x={g >= 0 ? x(g) + 5 : x(g) - 5} y={y0 + 13} textAnchor={g >= 0 ? "start" : "end"} fontSize={11} fill="var(--color-ink)">
                {pp(g, 2)} <tspan fill="var(--color-muted)">n={b.n}</tspan>
              </text>
            </g>
          );
        })}
      </svg>
      <div className="mt-2">
        <Legend
          items={[
            { label: "Polymarket higher", color: VENUE_COLOR.polymarket, kind: "rect" },
            { label: "Kalshi higher", color: VENUE_COLOR.kalshi, kind: "rect" },
          ]}
        />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------- table

type Sort = "gap" | "annual" | "profit";

function edgeText(r: Row) {
  const e = r.edge!;
  const ann = e.annualized != null ? `, ${(e.annualized * 100).toFixed(e.annualized < 0.1 ? 1 : 0)}%/yr over ${Math.round(e.days ?? 0)}d` : "";
  return `buy ${e.buy_on === "kalshi" ? "Kalshi" : "Polymarket"}, +${(e.net * 100).toFixed(2)}c net x ${compact(e.contracts ?? 0)} = $${compact(e.profit_usd ?? 0)}${ann}`;
}

function OutcomeTable({ rows }: { rows: Row[] }) {
  const [group, setGroup] = useState<string>("all");
  const [sort, setSort] = useState<Sort>("gap");
  const [all, setAll] = useState(false);
  const groups = [...new Set(rows.map((r) => r.event.group))];
  const shown = rows
    .filter((r) => group === "all" || r.event.group === group)
    .sort((a, b) =>
      sort === "gap"
        ? Math.abs(b.gap ?? 0) - Math.abs(a.gap ?? 0)
        : sort === "annual"
          ? (b.edge && b.edge.net > 0 ? b.edge.annualized ?? 0 : -1) - (a.edge && a.edge.net > 0 ? a.edge.annualized ?? 0 : -1)
          : (b.edge && b.edge.net > 0 ? b.edge.profit_usd ?? 0 : -1) - (a.edge && a.edge.net > 0 ? a.edge.profit_usd ?? 0 : -1),
    );
  const visible = all ? shown : shown.slice(0, 20);

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
        {["all", ...groups].map((g) => (
          <button
            key={g}
            onClick={() => setGroup(g)}
            className={`rounded-md border px-2.5 py-1 ${group === g ? "border-engine/60 bg-engine/10 text-ink" : "border-line text-ink-2 hover:text-ink"}`}
          >
            {g === "all" ? "All" : GROUPS[g] ?? g}
          </button>
        ))}
        <label className="ml-auto flex items-center gap-2 text-muted">
          sort
          <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} className="!w-auto !py-1 text-xs">
            <option value="gap">largest gap</option>
            <option value="annual">best annual return</option>
            <option value="profit">most dollars at depth</option>
          </select>
        </label>
      </div>
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full min-w-[760px] text-xs">
          <thead className="bg-surface-2 text-muted">
            <tr>
              <th className="px-3 py-2 text-left font-medium">Event</th>
              <th className="px-3 py-2 text-left font-medium">Outcome</th>
              <th className="px-3 py-2 text-right font-medium">Kalshi bid/ask</th>
              <th className="px-3 py-2 text-right font-medium">Polymarket bid/ask</th>
              <th className="px-3 py-2 text-right font-medium">Gap</th>
              <th className="px-3 py-2 text-left font-medium">Books</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((r) => (
              <tr key={`${r.event.id}:${r.kalshi.market_id}`} className="border-t border-line align-top">
                <td className="px-3 py-2 text-ink-2">
                  <div className="max-w-[220px] truncate" title={r.event.title}>
                    {r.event.title}
                  </div>
                </td>
                <td className="px-3 py-2 text-ink">{r.label}</td>
                <td className="tnum px-3 py-2 text-right font-mono text-ink-2">
                  {px(r.kalshi.bid)}/{px(r.kalshi.ask)}
                </td>
                <td className="tnum px-3 py-2 text-right font-mono text-ink-2">
                  {px(r.polymarket.bid)}/{px(r.polymarket.ask)}
                </td>
                <td className="tnum px-3 py-2 text-right font-mono text-ink">{pp(r.gap, 2)}</td>
                <td className="px-3 py-2 text-ink-2">
                  {r.edge && r.edge.net > 0 ? (
                    <span className="inline-flex flex-wrap items-center gap-1.5">
                      {material(r) ? <Tag tone="engine">worth it</Tag> : <Tag>crossed</Tag>}
                      <span>{edgeText(r)}</span>
                    </span>
                  ) : r.edge ? (
                    <span className="text-muted">crossed {(r.edge.gross * 100).toFixed(1)}c, fees eat it</span>
                  ) : r.outside_spread ? (
                    <span className="text-muted">mids outside each other&apos;s spread</span>
                  ) : (
                    <span className="text-muted">consistent</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-2 flex items-center justify-between text-xs text-muted">
        <span>
          {visible.length} of {shown.length} outcomes. Prices in cents.
        </span>
        {shown.length > 20 && (
          <button onClick={() => setAll(!all)} className="text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
            {all ? "show top 20" : "show all"}
          </button>
        )}
      </div>
    </div>
  );
}

import { useMemo, useState } from "react";
import Silk from "../components/reactbits/Silk";
import DecryptedText from "../components/reactbits/DecryptedText";
import { LaunchPanel } from "../components/terminal/LaunchPanel";
import { TerminalView } from "../components/terminal/TerminalView";
import { Card, CardTitle, Tag } from "../components/ui";
import { useData } from "../lib/data";
import { eventsFromRun, fold } from "../lib/runstate";
import { Link, runPath, useQuery, useTitle } from "../lib/router";
import { ago, usdCost } from "../lib/format";

export function TerminalPage() {
  useTitle("Terminal");
  const { data, live, stop, stopping, status, site } = useData();
  const query = useQuery();
  const [stopError, setStopError] = useState<string | null>(null);

  // Most recent stored run, shown until a live run starts.
  const latest = useMemo(() => {
    if (!data) return null;
    const runs = Object.values(data.runs).sort((a, b) => b.started_at.localeCompare(a.started_at));
    return runs[0] ?? null;
  }, [data]);
  const replay = useMemo(() => (data && latest ? fold(eventsFromRun(latest, data)) : null), [data, latest]);

  const showingLive = live.runId != null;
  const s = showingLive ? live : replay;
  const running = live.status === "running";

  const statusLine = showingLive
    ? running
      ? `LIVE . ${live.round === 0 ? "BLIND ROUND" : `ROUND ${live.round} OF ${live.rounds}`} . ${live.calls} CALLS . ${usdCost(live.spent)}`
      : live.status === "error"
        ? "RUN FAILED"
        : `FINISHED . ${live.finished?.status === "completed" ? "COMPLETE" : live.finished?.status === "aborted_budget" ? "STOPPED AT BUDGET CAP" : "STOPPED BY USER"}`
    : latest
      ? `MOST RECENT RUN . ${ago(latest.finished_at).toUpperCase()}`
      : "NO RUNS YET";

  return (
    <div>
      <header className="relative isolate overflow-hidden border-b border-line">
        <div className="absolute inset-0 -z-20 opacity-80">
          <Silk color="#173f7c" sheenColor="#7fb2ff" speed={2.4} scale={1.2} noiseIntensity={1.1} rotation={0.15} />
        </div>
        <div className="absolute inset-0 -z-10 bg-gradient-to-b from-page/0 via-page/45 to-page" />
        <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-4 py-6 sm:px-6 lg:flex-row lg:items-end lg:justify-between">
          <div className="min-w-0">
            <div className="font-mono text-[11px] tracking-[0.22em] text-engine">SIMULATION TERMINAL</div>
            <h1 className="mt-1.5 max-w-4xl text-xl font-semibold leading-snug text-ink sm:text-2xl">
              {s?.questionText ? <DecryptedText key={s.runId ?? ""} text={s.questionText} animateOn="view" sequential speed={14} revealDirection="start" encryptedClassName="text-muted" /> : "No simulation on screen"}
            </h1>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <span className={`font-mono text-[11px] tracking-wider ${running ? "text-engine" : "text-ink-2"}`}>{statusLine}</span>
              {s?.mode === "market_informed" && <Tag tone="engine">market-informed</Tag>}
              {s?.runId && !running && (
                <Link to={runPath(s.runId)} className="font-mono text-[11px] text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
                  open run page
                </Link>
              )}
            </div>
          </div>
          {running && (
            <div className="flex shrink-0 flex-col items-start gap-1 lg:items-end">
              <button
                onClick={() => stop().catch((e) => setStopError(String(e?.message ?? e)))}
                disabled={stopping}
                className="rounded-lg border border-critical/60 bg-critical/10 px-4 py-2 text-xs font-semibold text-critical hover:bg-critical/20 disabled:opacity-60"
              >
                {stopping ? "Stopping after in-flight calls..." : "Stop run"}
              </button>
              {stopError && <span className="text-[11px] text-critical">{stopError}</span>}
            </div>
          )}
        </div>
      </header>

      <div className="mx-auto max-w-[1600px] px-4 py-6 sm:px-6">
        {status !== "ready" && site === "engine" ? (
          <Card>
            <p className="text-sm text-ink-2">The terminal needs a connected engine server. See the notice above.</p>
          </Card>
        ) : s ? (
          <TerminalView
            s={s}
            side={
              <Card>
                <CardTitle note={running ? "locked while a run is in progress" : undefined}>{running ? "Run in progress" : "New simulation"}</CardTitle>
                {running ? (
                  <p className="text-xs leading-relaxed text-ink-2">
                    Agents are being called live. Each trading round, every agent sees the price and its bankroll, returns a belief, and the engine sizes a Kelly trade. Stopping keeps everything recorded so
                    far as a partial run.
                  </p>
                ) : (
                  <LaunchPanel initialQuestion={query.get("q") ?? undefined} />
                )}
              </Card>
            }
          />
        ) : (
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_420px]">
            <Card>
              <CardTitle>No runs yet</CardTitle>
              <p className="text-sm leading-relaxed text-ink-2">
                Nothing has been simulated on this engine. Launch the first run on the right: it streams here live, agent by agent, with every forecast, every purchase and the consensus forming in real
                time.
              </p>
            </Card>
            <Card>
              <CardTitle>New simulation</CardTitle>
              <LaunchPanel initialQuestion={query.get("q") ?? undefined} />
            </Card>
          </div>
        )}
      </div>
    </div>
  );
}

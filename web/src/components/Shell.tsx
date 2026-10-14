import { useState, type ReactNode } from "react";
import { Link, usePath } from "../lib/router";
import { useData } from "../lib/data";
import { engineConfig } from "../lib/engineSource";

const NAV: [string, string][] = [
  ["/", "Terminal"],
  ["/runs", "Runs"],
  ["/agents", "Agents"],
  ["/questions", "Questions"],
  ["/markets", "Markets"],
  ["/track-record", "Track record"],
  ["/lab", "Lab"],
  ["/how-it-works", "How it works"],
  ["/api", "API"],
];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePath();
  const [connect, setConnect] = useState(false);
  const active = (to: string) => (to === "/" ? path === "/" : path === to || path.startsWith(`${to}/`));
  return (
    <div className="flex min-h-screen flex-col overflow-x-clip bg-page text-ink">
      <nav className="sticky top-0 z-40 border-b border-line bg-page/80 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-5 px-4 sm:px-6">
          <Link to="/" className="shrink-0 font-mono text-[13px] font-semibold tracking-[0.18em] text-ink">
            CONSENSUS<span className="text-engine">//</span>ENGINE
          </Link>
          {__SITE__ === "demo" && <span className="shrink-0 rounded border border-warn/60 px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wider text-warn">DEMO</span>}
          <div className="no-scrollbar -mx-1 flex min-w-0 flex-1 items-center gap-1 overflow-x-auto px-1 text-xs">
            {NAV.map(([to, label]) => (
              <Link
                key={to}
                to={to}
                className={`shrink-0 rounded-md px-2.5 py-1.5 transition ${active(to) ? "bg-surface-2 text-ink" : "text-ink-2 hover:text-ink"}`}
              >
                {label}
              </Link>
            ))}
          </div>
          <EngineStatus onClick={() => setConnect(true)} />
        </div>
      </nav>
      <Banners onConnect={() => setConnect(true)} />
      <main className="flex-1">{children}</main>
      <Footer />
      {connect && <ConnectDialog onClose={() => setConnect(false)} />}
    </div>
  );
}

function EngineStatus({ onClick }: { onClick: () => void }) {
  const { status, live, site, health } = useData();
  const text =
    status === "loading"
      ? "CONNECTING"
      : status === "unreachable"
        ? "ENGINE OFFLINE"
        : status === "auth"
          ? "PASSWORD NEEDED"
          : status === "error"
            ? "ENGINE ERROR"
            : live.status === "running"
              ? `RUNNING R${live.round ?? 0}/${live.rounds}`
              : health?.provider_problem
                ? "NOT READY"
                : "READY";
  const tone = status === "ready" ? (health?.provider_problem ? "text-warn" : live.status === "running" ? "text-engine" : "text-ink-2") : status === "loading" ? "text-muted" : "text-critical";
  return (
    <button
      onClick={site === "engine" ? onClick : undefined}
      className={`hidden shrink-0 rounded-md border border-line px-2.5 py-1 font-mono text-[11px] tracking-wider sm:block ${tone} ${site === "engine" ? "hover:border-engine/60" : "cursor-default"}`}
      title={site === "engine" ? "Engine connection settings" : undefined}
    >
      {text}
    </button>
  );
}

function Banners({ onConnect }: { onConnect: () => void }) {
  const { status, problem, health, where, site } = useData();
  if (site === "demo") return null;
  let body: ReactNode = null;
  if (status === "unreachable")
    body = (
      <>
        <b className="text-ink">Engine server not reachable</b> at <span className="font-mono">{where}</span>. Nothing on this site is shown without it. Start it locally with{" "}
        <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-ink">uv run consensus-engine serve</code>, or connect to the hosted engine.
      </>
    );
  else if (status === "auth") body = <><b className="text-ink">This engine is password protected.</b> Enter the engine password to view and launch runs.</>;
  else if (status === "error") body = <><b className="text-ink">Engine error:</b> {problem}</>;
  else if (status === "ready" && health?.provider_problem)
    body = (
      <>
        <b className="text-ink">Runs cannot start yet:</b> {health.provider_problem}. Everything already stored is viewable; launching needs the key on the engine server.
      </>
    );
  if (!body) return null;
  const critical = status !== "ready";
  return (
    <div className={`border-b ${critical ? "border-critical/30 bg-critical/[0.06]" : "border-warn/30 bg-warn/[0.06]"}`}>
      <div className="mx-auto flex max-w-[1600px] flex-col gap-2 px-4 py-2.5 text-xs text-ink-2 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <p className="leading-relaxed">{body}</p>
        {status !== "ready" && (
          <button onClick={onConnect} className="shrink-0 self-start rounded-md border border-line px-3 py-1 text-ink hover:border-engine/60 sm:self-auto">
            {status === "auth" ? "Enter password" : "Connect"}
          </button>
        )}
      </div>
    </div>
  );
}

function ConnectDialog({ onClose }: { onClose: () => void }) {
  const { refresh } = useData();
  const [url, setUrl] = useState(engineConfig.url());
  const [token, setToken] = useState(engineConfig.token() ?? "");
  const save = async () => {
    engineConfig.setUrl(url.trim() && url.trim() !== engineConfig.defaultUrl ? url.trim() : null);
    engineConfig.setToken(token.trim() || null);
    onClose();
    await refresh();
  };
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm" onClick={onClose}>
      <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-base font-semibold">Engine connection</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          Point this site at a running engine server: your machine (<span className="font-mono">http://localhost:8000</span>) or the hosted engine. Stored in this browser only.
        </p>
        <label className="mt-5 block text-xs text-muted">
          Engine URL
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder={engineConfig.defaultUrl || window.location.origin} className="field mt-1 font-mono" />
        </label>
        <label className="mt-3 block text-xs text-muted">
          Password (only if the engine sets ENGINE_PASSWORD)
          <input value={token} onChange={(e) => setToken(e.target.value)} type="password" autoComplete="current-password" className="field mt-1" />
        </label>
        <div className="mt-6 flex justify-end gap-2">
          <button onClick={onClose} className="rounded-lg border border-line px-3 py-1.5 text-xs text-ink-2 hover:text-ink">
            Cancel
          </button>
          <button onClick={save} className="rounded-lg border border-engine/60 bg-engine/15 px-3 py-1.5 text-xs font-semibold text-engine hover:bg-engine/25">
            Save and reconnect
          </button>
        </div>
      </div>
    </div>
  );
}

function Footer() {
  const { data, site } = useData();
  return (
    <footer className="mt-16 border-t border-line">
      <div className="mx-auto grid max-w-[1600px] gap-6 px-4 py-8 text-xs text-muted sm:px-6 md:grid-cols-[1.6fr_1fr]">
        <p className="leading-relaxed">
          Consensus Engine produces forecasts, not wagers. Agents trade simulated credits only: there is no real money, no deposits, no user betting and no payouts anywhere in the system. External prices
          are read-only public data from Polymarket and Kalshi.
          {site === "demo" && <span className="text-warn"> This is the demo build: agents, reasoning, runs and outcomes are scripted. No model is called.</span>}
        </p>
        {data && (
          <div className="space-y-1 font-mono md:text-right">
            <div>
              {data.config.models.length} models . {data.config.personas.length} personas . LMSR b {data.config.market.liquidity_b.toLocaleString()} . Kelly x{data.config.market.kelly_fraction}
            </div>
            <div>
              leakage policy {data.config.leakage_policy} . budget cap ${data.config.budget.max_usd_per_run.toFixed(2)}/run
            </div>
          </div>
        )}
      </div>
    </footer>
  );
}

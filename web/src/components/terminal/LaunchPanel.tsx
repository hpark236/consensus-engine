import { useEffect, useMemo, useState } from "react";
import StarBorder from "../reactbits/StarBorder";
import { useData } from "../../lib/data";
import { Link } from "../../lib/router";
import { daysUntil, shortModel, usdCost } from "../../lib/format";
import type { EngineExport, RunRequest } from "../../lib/types";

// Rough tokens per call for the pre-launch estimate (prompt ~900 in; low-effort reasoning plus
// the JSON reply ~450 out). The engine's budget cap is the real guard.
const EST_IN = 900;
const EST_OUT = 450;

export function estimateCost(data: EngineExport, agentIds: string[], rounds: number) {
  const price = new Map(data.config.models.map((m) => [m.id, m]));
  let per = 0;
  for (const id of agentIds) {
    const m = price.get(id.split("::")[0]);
    if (m) per += (EST_IN * m.input_usd_per_mtok + EST_OUT * m.output_usd_per_mtok) / 1e6;
  }
  return per * (rounds + 1);
}

export function LaunchPanel({ initialQuestion }: { initialQuestion?: string }) {
  const { data, health, live, launch, site } = useData();
  const cfg = data?.config;
  const open = useMemo(() => (data?.questions ?? []).filter((q) => !q.resolution && daysUntil(q.resolves_at) > 0), [data]);
  const roster = data?.engine?.roster ?? data?.agents.map((a) => a.id) ?? [];
  const [qid, setQid] = useState(initialQuestion ?? "");
  const [rounds, setRounds] = useState(3);
  const [b, setB] = useState(1000);
  const [kelly, setKelly] = useState(0.25);
  const [budget, setBudget] = useState(2);
  const [informed, setInformed] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [rerun, setRerun] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!cfg) return;
    setRounds(cfg.simulation.rounds);
    setB(cfg.market.liquidity_b);
    setKelly(cfg.market.kelly_fraction);
    setBudget(cfg.budget.max_usd_per_run);
  }, [cfg]);
  useEffect(() => setSelected(new Set(roster)), [roster.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!qid && open.length) setQid(initialQuestion && open.some((q) => q.id === initialQuestion) ? initialQuestion : open[0].id);
  }, [open, qid, initialQuestion]);

  if (!data || !cfg) return null;
  const q = data.questions.find((x) => x.id === qid);
  const hasRuns = (q?.run_ids.length ?? 0) > 0;
  const linked = (q?.external_refs.length ?? 0) > 0;
  const models = cfg.models.map((m) => m.id);
  const personas = cfg.personas;
  const est = estimateCost(data, [...selected], rounds);
  const leaky = q ? cfg.models.filter((m) => m.knowledge_cutoff > q.resolves_at).map((m) => shortModel(m.id)) : [];

  const blocker =
    live.status === "running"
      ? "A run is in progress."
      : health?.provider_problem
        ? `Engine not ready: ${health.provider_problem}.`
        : !q
          ? open.length
            ? "Pick a question."
            : "No open questions. Register one first."
          : hasRuns && !rerun
            ? "This question already has a run; tick rerun to start another."
            : selected.size === 0
              ? "Select at least one agent."
              : informed && !linked
                ? "Market-informed mode needs a linked Polymarket or Kalshi market."
                : null;

  const toggle = (ids: string[], on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
      return next;
    });

  const submit = async () => {
    if (blocker || !q) return;
    setBusy(true);
    setError(null);
    const req: RunRequest = { question_id: q.id, rounds, liquidity_b: b, kelly_fraction: kelly, budget_usd: budget, market_informed: informed, rerun, agent_ids: selected.size === roster.length ? undefined : [...selected] };
    try {
      await launch(req);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <label className="block text-xs text-muted">
        Question
        <select value={qid} onChange={(e) => (setQid(e.target.value), setRerun(false), setInformed(false))} className="mt-1 w-full">
          {open.length === 0 && <option value="">No open questions</option>}
          {open.map((x) => (
            <option key={x.id} value={x.id}>
              {x.text.length > 80 ? `${x.text.slice(0, 78)}...` : x.text}
            </option>
          ))}
        </select>
      </label>
      <div className="-mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted">
        {q && <span>resolves {q.resolves_at}</span>}
        {q && <span>{q.run_ids.length} previous runs</span>}
        {q && <span>{linked ? `${q.external_refs.length} linked venue market${q.external_refs.length > 1 ? "s" : ""}` : "no linked venues"}</span>}
        <Link to="/questions/new" className="ml-auto text-ink-2 underline decoration-line underline-offset-2 hover:text-ink">
          Register a question
        </Link>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <Num label="Trading rounds" value={rounds} set={setRounds} min={1} max={10} step={1} />
        <Num label="Budget cap (USD)" value={budget} set={setBudget} min={0.1} max={50} step={0.1} />
        <Num label="Liquidity b" value={b} set={setB} min={50} max={20000} step={50} />
        <Num label="Kelly fraction" value={kelly} set={setKelly} min={0.05} max={1} step={0.05} />
      </div>

      <div className="space-y-2 text-xs">
        <Check on={informed} set={setInformed} disabled={!linked}>
          Market-informed: show linked venue prices to agents in trading rounds (scored separately)
        </Check>
        {hasRuns && (
          <Check on={rerun} set={setRerun}>
            Rerun: start another market for this question (positions settle into the same bankrolls)
          </Check>
        )}
      </div>

      <div>
        <div className="mb-1.5 flex items-baseline justify-between text-xs">
          <span className="text-muted">
            Agents <span className="text-ink-2">{selected.size}</span> of {roster.length}
          </span>
          <span className="space-x-2">
            <button onClick={() => toggle(roster, true)} className="text-ink-2 hover:text-ink">
              all
            </button>
            <button onClick={() => toggle(roster, false)} className="text-ink-2 hover:text-ink">
              none
            </button>
          </span>
        </div>
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-[11px]">
            <thead>
              <tr className="text-muted">
                <th className="px-2 py-1.5 text-left font-medium">model</th>
                {personas.map((p) => (
                  <th key={p.id} className="px-1 py-1.5 text-center font-medium" title={p.name}>
                    <button onClick={() => toggle(models.map((m) => `${m}::${p.id}`).filter((id) => roster.includes(id)), !models.every((m) => selected.has(`${m}::${p.id}`)))} className="hover:text-ink">
                      {p.name.split(" ")[0]}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {models.map((m) => {
                const row = personas.map((p) => `${m}::${p.id}`).filter((id) => roster.includes(id));
                const cut = cfg.models.find((x) => x.id === m)!.knowledge_cutoff;
                const excluded = q != null && cut > q.resolves_at;
                return (
                  <tr key={m} className="border-t border-line">
                    <td className="px-2 py-1">
                      <button onClick={() => toggle(row, !row.every((id) => selected.has(id)))} className={`whitespace-nowrap font-mono hover:text-ink ${excluded ? "text-muted line-through" : "text-engine"}`} title={`knowledge cutoff ${cut}`}>
                        {shortModel(m)}
                      </button>
                    </td>
                    {personas.map((p) => {
                      const id = `${m}::${p.id}`;
                      return (
                        <td key={p.id} className="px-1 py-1 text-center">
                          {roster.includes(id) ? <input type="checkbox" checked={selected.has(id)} onChange={(e) => toggle([id], e.target.checked)} aria-label={`${m} ${p.name}`} className="accent-[#3987e5]" /> : <span className="text-muted">.</span>}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {leaky.length > 0 && <p className="mt-1.5 text-[11px] text-warn">Knowledge cutoff after resolution, excluded by the leakage rule: {leaky.join(", ")}.</p>}
      </div>

      <div className="rounded-lg border border-line bg-page/60 px-3 py-2 font-mono text-[11px] text-ink-2">
        {selected.size} agents x {rounds + 1} calls . estimated {usdCost(est)} (rough, from list prices) . hard cap {usdCost(budget)}
        {data.engine && (
          <div className="text-muted">
            last 24h {usdCost(data.engine.spent_last_24h_usd)} of {usdCost(data.engine.daily_budget_usd)} daily cap
          </div>
        )}
      </div>

      {error && <p className="rounded-lg border border-critical/40 bg-critical/[0.06] px-3 py-2 text-xs text-critical">{error}</p>}
      {blocker && <p className="text-xs text-muted">{blocker}</p>}
      <StarBorder
        as="button"
        onClick={submit}
        disabled={!!blocker || busy}
        color={blocker ? "#383835" : "#3987e5"}
        backgroundColor="#0e1117"
        textColor={blocker ? "#898781" : "#f0efec"}
        className={`w-full ${blocker || busy ? "cursor-not-allowed" : ""}`}
      >
        {busy ? "Launching..." : site === "demo" ? "Launch simulation" : "Launch live simulation"}
      </StarBorder>
    </div>
  );
}

function Num({ label, value, set, min, max, step }: { label: string; value: number; set: (v: number) => void; min: number; max: number; step: number }) {
  return (
    <label className="block text-xs text-muted">
      {label}
      <input type="number" value={value} min={min} max={max} step={step} onChange={(e) => set(Number(e.target.value))} className="field mt-1 tnum" />
    </label>
  );
}

function Check({ on, set, disabled, children }: { on: boolean; set: (v: boolean) => void; disabled?: boolean; children: React.ReactNode }) {
  return (
    <label className={`flex items-start gap-2 ${disabled ? "text-muted" : "text-ink-2"}`}>
      <input type="checkbox" checked={on} disabled={disabled} onChange={(e) => set(e.target.checked)} className="mt-0.5 accent-[#3987e5]" />
      <span>{children}</span>
    </label>
  );
}

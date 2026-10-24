// DEMO ONLY. Scripted stand-in for the engine server, used by the demo build via the
// "@source" alias (vite.config.ts). Runs "execute" by playing a scripted event stream.
import { fold } from "../lib/runstate";
import { SourceError, type EngineSource } from "../lib/source";
import type { EngineEvent, EngineExport, NewQuestion, RunRequest, XVenueReport } from "../lib/types";
import recordedXVenue from "./xvenue-recorded.json";
import { DEMO_SENTINEL } from "./script";
import { buildWorld, recompute, runFromEvents, scriptedRun } from "./world";

interface LiveDemo {
  events: EngineEvent[];
  done: boolean;
  stop: boolean;
  listeners: Set<() => void>;
}

let world: EngineExport | null = null;
const live = new Map<string, LiveDemo>();
let active: string | null = null;

const getWorld = () => (world ??= buildWorld());
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const source: EngineSource = {
  kind: "demo",
  describe: () => `demo engine (${DEMO_SENTINEL})`,
  async health() {
    return { ok: true, version: "demo", auth_required: false, provider: "openrouter", provider_problem: null, active_run: active, daily_budget_usd: 10 };
  },
  async state() {
    const w = getWorld();
    w.engine = { ...w.engine!, active_run: active };
    return JSON.parse(JSON.stringify(w));
  },
  async launch(req: RunRequest) {
    const w = getWorld();
    if (active) throw new SourceError(`run ${active} is still in progress`, 409);
    const q = w.questions.find((x) => x.id === req.question_id);
    if (!q) throw new SourceError("unknown question", 404);
    if (q.resolution) throw new SourceError("question is already resolved; nothing to forecast", 400);
    if (q.run_ids.length && !req.rerun) throw new SourceError("this question already has a run. Each run settles into the same bankrolls, so reruns are opt-in", 400);
    if (req.agent_ids && !req.agent_ids.length) throw new SourceError("select at least one agent", 400);
    const runId = `demo${Math.random().toString(16).slice(2, 10)}${Date.now().toString(16)}`;
    const steps = scriptedRun(w, q, {
      runId,
      start: new Date(),
      rounds: req.rounds,
      b: req.liquidity_b,
      kelly: req.kelly_fraction,
      budget: req.budget_usd,
      agentIds: req.agent_ids,
      mode: req.market_informed ? "market_informed" : "independent",
    });
    const run: LiveDemo = { events: [], done: false, stop: false, listeners: new Set() };
    live.set(runId, run);
    active = runId;
    const wake = () => run.listeners.forEach((l) => l());
    void (async () => {
      for (const step of steps) {
        if (run.stop && step.event.type !== "run_finished") continue;
        await sleep(step.delay);
        let e = { ...step.event, t: new Date().toISOString() } as EngineEvent;
        if (e.type === "run_finished" && run.stop) {
          const st = fold(run.events);
          e = { ...e, status: "aborted_user", error: "stopped by user", final_price: st.price, spent_usd: st.spent, llm_calls: st.calls, n_trades: st.pricePath.length - 1 };
        }
        run.events.push({ ...e, seq: run.events.length });
        wake();
      }
      const stored = runFromEvents(run.events);
      w.runs[stored.id] = stored;
      q.run_ids.push(stored.id);
      recompute(w);
      w.engine!.spent_last_24h_usd += stored.cost_usd;
      run.done = true;
      active = null;
      wake();
    })();
    return { run_id: runId };
  },
  async follow(runId, onEvent, signal, after = 0) {
    const run = live.get(runId);
    if (!run) throw new SourceError("no live event log for this run", 404);
    let i = after;
    while (!signal.aborted) {
      while (i < run.events.length) onEvent(run.events[i++]);
      if (run.done) return;
      await new Promise<void>((resolve) => {
        const l = () => {
          run.listeners.delete(l);
          resolve();
        };
        run.listeners.add(l);
        signal.addEventListener("abort", l, { once: true });
      });
    }
  },
  async stop(runId) {
    const run = live.get(runId);
    if (!run || run.done) throw new SourceError("run is not in progress", 404);
    run.stop = true;
  },
  async live() {
    if (!active) return null;
    return { run_id: active, question_id: "", done: false };
  },
  async addQuestion(nq: NewQuestion) {
    const w = getWorld();
    const id = nq.id || nq.text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60);
    if (w.questions.some((q) => q.id === id)) throw new SourceError(`question id ${id} already exists`, 409);
    w.questions.push({ id, text: nq.text, resolution_criteria: nq.resolution_criteria, context: nq.context ?? "", resolves_at: nq.resolves_at, created_at: new Date().toISOString(), resolution: null, external_refs: [], run_ids: [] });
    return { id };
  },
  async resolve(questionId, outcome) {
    const w = getWorld();
    const q = w.questions.find((x) => x.id === questionId);
    if (!q) throw new SourceError("unknown question", 404);
    if (q.resolution) throw new SourceError("already resolved", 400);
    if (!q.run_ids.length) throw new SourceError("question has no runs to resolve", 400);
    q.resolution = { outcome, resolved_at: new Date().toISOString() };
    recompute(w);
    return { agents_settled: new Set(q.run_ids.flatMap((id) => w.runs[id].positions.map((p) => p.agent_id))).size };
  },
  // Real venue prices, but a recorded snapshot (the demo has no engine server to fetch live).
  async xvenue() {
    return recordedXVenue as unknown as XVenueReport;
  },
};

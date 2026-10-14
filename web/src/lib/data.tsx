import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, useState, type ReactNode } from "react";
import { source } from "@source";
import { SourceError } from "./source";
import { emptyTerminal, reduce, type TerminalState } from "./runstate";
import type { EngineEvent, EngineExport, Health, RunRequest } from "./types";

type Status = "loading" | "ready" | "unreachable" | "auth" | "error";

interface DataCtx {
  site: "engine" | "demo";
  where: string;
  status: Status;
  problem: string | null;
  health: Health | null;
  data: EngineExport | null;
  refresh: () => Promise<void>;
  /** The run the terminal is following live (null state when none). */
  live: TerminalState;
  launch: (req: RunRequest) => Promise<string>;
  stop: () => Promise<void>;
  stopping: boolean;
}

const Ctx = createContext<DataCtx | null>(null);

type LiveAction = { kind: "event"; e: EngineEvent } | { kind: "reset" };

function liveReducer(s: TerminalState, a: LiveAction): TerminalState {
  return a.kind === "reset" ? emptyTerminal : reduce(s, a.e);
}

export function DataProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [problem, setProblem] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [data, setData] = useState<EngineExport | null>(null);
  const [live, dispatch] = useReducer(liveReducer, emptyTerminal);
  const [stopping, setStopping] = useState(false);
  const following = useRef<{ runId: string; ctrl: AbortController } | null>(null);

  const refresh = useCallback(async () => {
    try {
      const h = await source.health();
      setHealth(h);
      const d = await source.state();
      setData(d);
      setStatus("ready");
      setProblem(null);
    } catch (e) {
      const err = e instanceof SourceError ? e : new SourceError(String(e), -1);
      setProblem(err.message);
      setStatus(err.status === 0 ? "unreachable" : err.status === 401 ? "auth" : "error");
    }
  }, []);

  const follow = useCallback(
    (runId: string) => {
      if (following.current?.runId === runId) return;
      following.current?.ctrl.abort();
      const ctrl = new AbortController();
      following.current = { runId, ctrl };
      dispatch({ kind: "reset" });
      setStopping(false);
      let seen = 0;
      const onEvent = (e: EngineEvent) => {
        seen = (e.seq ?? seen) + 1;
        dispatch({ kind: "event", e });
        if (e.type === "run_finished" || e.type === "run_error") {
          setStopping(false);
          void refresh();
        }
      };
      // Reconnect a dropped stream from the last sequence number until the run ends.
      const loop = async () => {
        for (let attempt = 0; attempt < 30 && !ctrl.signal.aborted; attempt++) {
          try {
            await source.follow(runId, onEvent, ctrl.signal, seen);
            return;
          } catch (e) {
            if (ctrl.signal.aborted || (e instanceof SourceError && e.status === 404)) return;
            await new Promise((r) => setTimeout(r, Math.min(1000 * 2 ** attempt, 8000)));
          }
        }
      };
      void loop();
    },
    [refresh],
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Pick up a run already in progress (e.g. launched from another tab or the CLI's server).
  useEffect(() => {
    const active = data?.engine?.active_run ?? health?.active_run;
    if (active) follow(active);
  }, [data?.engine?.active_run, health?.active_run, follow]);

  useEffect(() => () => following.current?.ctrl.abort(), []);

  const launch = useCallback(
    async (req: RunRequest) => {
      const { run_id } = await source.launch(req);
      follow(run_id);
      return run_id;
    },
    [follow],
  );

  const stop = useCallback(async () => {
    if (!live.runId) return;
    setStopping(true);
    try {
      await source.stop(live.runId);
    } catch (e) {
      setStopping(false);
      throw e;
    }
  }, [live.runId]);

  const value = useMemo<DataCtx>(
    () => ({ site: source.kind, where: source.describe(), status, problem, health, data, refresh, live, launch, stop, stopping }),
    [status, problem, health, data, refresh, live, launch, stop, stopping],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useData() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useData outside DataProvider");
  return ctx;
}

export { source };

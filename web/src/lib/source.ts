import type { EngineEvent, EngineExport, Health, NewQuestion, RunRequest, XVenueReport } from "./types";

/**
 * Where the UI gets its data. The engine build talks to the engine server over HTTP; the demo
 * build swaps in a scripted source (src/demo) through a build-time alias, so demo code never
 * ships in the engine bundle.
 */
export interface EngineSource {
  kind: "engine" | "demo";
  /** Human-readable location, e.g. the engine URL. */
  describe(): string;
  health(): Promise<Health>;
  state(): Promise<EngineExport>;
  launch(req: RunRequest): Promise<{ run_id: string }>;
  /** Stream a run's events from `after`; resolves when the run ends or `signal` aborts. */
  follow(runId: string, onEvent: (e: EngineEvent) => void, signal: AbortSignal, after?: number): Promise<void>;
  stop(runId: string): Promise<void>;
  live(): Promise<{ run_id: string; question_id: string; done: boolean } | null>;
  addQuestion(q: NewQuestion): Promise<{ id: string }>;
  resolve(questionId: string, outcome: boolean, note: string): Promise<{ agents_settled: number }>;
  /** Polymarket vs Kalshi on the reviewed event pairs; `refresh` skips the server's reuse window. */
  xvenue(refresh?: boolean): Promise<XVenueReport>;
}

export class SourceError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

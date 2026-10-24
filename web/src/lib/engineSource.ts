import { SourceError, type EngineSource } from "./source";
import type { EngineEvent, EngineExport, Health, NewQuestion, RunRequest, XVenueReport } from "./types";

// Engine server URL: per-viewer override (Connect dialog), else the build default, else the
// page's own origin (when the engine server serves this UI itself).
const URL_KEY = "ce.engineUrl";
const TOKEN_KEY = "ce.engineToken";

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null) {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
  } catch {
    /* storage unavailable: the value lasts for this page view only */
  }
}

let memoryToken: string | null = null;

export const engineConfig = {
  defaultUrl: (import.meta.env.VITE_ENGINE_URL as string | undefined)?.replace(/\/$/, "") ?? "",
  url(): string {
    return read(URL_KEY) ?? this.defaultUrl;
  },
  setUrl(url: string | null) {
    write(URL_KEY, url ? url.replace(/\/$/, "") : null);
  },
  token(): string | null {
    return read(TOKEN_KEY) ?? memoryToken;
  },
  setToken(token: string | null) {
    memoryToken = token;
    write(TOKEN_KEY, token);
  },
};

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = engineConfig.token();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${engineConfig.url()}${path}`, { ...init, headers });
  } catch {
    throw new SourceError(`engine server not reachable at ${engineConfig.url() || window.location.origin}`, 0);
  }
  if (!(res.headers.get("content-type") ?? "").includes("json")) {
    // Something answered, but not an engine server (e.g. a static host without /api).
    throw new SourceError(`no engine server at ${engineConfig.url() || window.location.origin}`, 0);
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* not JSON */
    }
    throw new SourceError(detail, res.status);
  }
  return res.json() as Promise<T>;
}

export const source: EngineSource = {
  kind: "engine",
  describe: () => engineConfig.url() || window.location.origin,
  health: () => call<Health>("/api/health"),
  state: () => call<EngineExport>("/api/state"),
  launch: (req: RunRequest) => call<{ run_id: string }>("/api/runs", { method: "POST", body: JSON.stringify(req) }),
  stop: async (runId: string) => {
    await call(`/api/runs/${encodeURIComponent(runId)}/stop`, { method: "POST" });
  },
  live: () => call("/api/live"),
  addQuestion: (q: NewQuestion) => call<{ id: string }>("/api/questions", { method: "POST", body: JSON.stringify(q) }),
  resolve: (id: string, outcome: boolean, note: string) =>
    call<{ agents_settled: number }>(`/api/questions/${encodeURIComponent(id)}/resolve`, { method: "POST", body: JSON.stringify({ outcome, note }) }),
  xvenue: (refresh = false) => call<XVenueReport>(`/api/xvenue${refresh ? "?refresh=true" : ""}`),

  async follow(runId: string, onEvent: (e: EngineEvent) => void, signal: AbortSignal, after = 0) {
    const headers = new Headers();
    const token = engineConfig.token();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const res = await fetch(`${engineConfig.url()}/api/runs/${encodeURIComponent(runId)}/events?after=${after}`, { headers, signal });
    if (!res.ok || !res.body) throw new SourceError(`event stream failed: HTTP ${res.status}`, res.status);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let nl: number;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (line) onEvent(JSON.parse(line) as EngineEvent);
      }
    }
  },
};

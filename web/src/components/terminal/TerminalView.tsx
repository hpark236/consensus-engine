import { useCallback, useState, type ReactNode } from "react";
import { useData } from "../../lib/data";
import { consensus, type TerminalState } from "../../lib/runstate";
import { personaName } from "../../lib/format";
import { Card, CardTitle } from "../ui";
import { AgentBoard } from "./AgentBoard";
import { AgentDrawer } from "./AgentDrawer";
import { ConsensusPanel } from "./ConsensusPanel";
import { EventTape } from "./EventTape";
import { LiveChart } from "./LiveChart";

/** The terminal body: consensus numbers, price chart, event tape, agent board, agent drawer. */
export function TerminalView({ s, side }: { s: TerminalState; side?: ReactNode }) {
  const { data } = useData();
  const [agent, setAgent] = useState<string | null>(null);
  const persona = useCallback((id: string) => (data ? personaName(data, id) : id), [data]);
  const c = consensus(s);
  const open = agent ? s.agents[agent] : null;
  const round = s.round == null ? "" : s.round === 0 ? "blind round" : `round ${s.round} of ${s.rounds}`;

  return (
    <div className="space-y-4">
      <ConsensusPanel s={s} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_400px]">
        <div className="min-w-0 space-y-4">
          <Card>
            <CardTitle note={s.status === "running" ? `live . ${round}` : s.mode === "market_informed" ? "market-informed run" : "independent run"}>Engine price after every trade</CardTitle>
            <LiveChart s={s} blind={c.blind} />
          </Card>
          <Card>
            <CardTitle note="click an agent to open its thought process">Event tape</CardTitle>
            <EventTape events={s.log} persona={persona} onAgent={setAgent} />
          </Card>
        </div>
        <div className="min-w-0 space-y-4">
          {side}
          <Card>
            <CardTitle note={s.excluded.length ? `${s.excluded.length} excluded by leakage rule` : undefined}>Agents</CardTitle>
            <AgentBoard s={s} persona={persona} onAgent={setAgent} />
          </Card>
        </div>
      </div>
      {open && <AgentDrawer a={open} price={s.price} persona={persona} onClose={() => setAgent(null)} />}
    </div>
  );
}

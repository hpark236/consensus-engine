import type { ReactNode } from "react";
import { Shell } from "./components/Shell";
import { MonteCarloLab } from "./components/MonteCarloLab";
import { TrackRecordPage } from "./components/TrackRecord";
import { Venues } from "./components/Venues";
import { CrossVenue } from "./components/CrossVenue";
import { Empty, Page } from "./components/ui";
import { DataProvider, useData } from "./lib/data";
import { match, usePath, useTitle } from "./lib/router";
import { AgentPage, AgentsPage } from "./pages/Agents";
import { ApiPage } from "./pages/Api";
import { HowItWorksPage } from "./pages/HowItWorks";
import { NewQuestionPage, QuestionPage, QuestionsPage } from "./pages/Questions";
import { RunPage, RunsPage } from "./pages/Runs";
import { TerminalPage } from "./pages/Terminal";

export default function App() {
  return (
    <DataProvider>
      <Shell>
        <Routes />
      </Shell>
    </DataProvider>
  );
}

function Routes() {
  const path = usePath();
  const { data, status } = useData();
  let m: Record<string, string> | null;

  // Pages that need engine data wait for it; the shell's banner explains when it is missing.
  const needsData = (el: (d: NonNullable<typeof data>) => ReactNode) =>
    data ? el(data) : status === "loading" ? <Loading /> : <Page><p className="text-sm text-muted">No engine data to show. See the notice above.</p></Page>;

  if (path === "/") return <TerminalPage />;
  if (path === "/runs") return needsData(() => <RunsPage />);
  if ((m = match("/runs/:id", path))) return needsData(() => <RunPage id={m!.id} />);
  if (path === "/agents") return needsData(() => <AgentsPage />);
  if ((m = match("/agents/:id", path))) return needsData(() => <AgentPage id={m!.id} />);
  if (path === "/questions") return needsData(() => <QuestionsPage />);
  if (path === "/questions/new") return needsData(() => <NewQuestionPage />);
  if ((m = match("/questions/:id", path))) return needsData(() => <QuestionPage id={m!.id} />);
  if (path === "/markets") return needsData((d) => <MarketsPage data={d} />);
  if (path === "/track-record") return needsData((d) => <TrackRecordPage data={d} />);
  if (path === "/lab") return <LabPage />;
  if (path === "/how-it-works") return <HowItWorksPage />;
  if (path === "/api") return <ApiPage />;
  return <NotFound />;
}

function MarketsPage({ data }: { data: NonNullable<ReturnType<typeof useData>["data"]> }) {
  useTitle("Markets");
  return (
    <>
      <CrossVenue />
      <Venues data={data} />
    </>
  );
}

function LabPage() {
  useTitle("Mechanism lab");
  return <MonteCarloLab />;
}

function Loading() {
  return (
    <Page>
      <p className="font-mono text-sm text-muted">Loading engine data...</p>
    </Page>
  );
}

function NotFound() {
  useTitle("Not found");
  return (
    <Page>
      <Empty title="Page not found">There is nothing at this address.</Empty>
    </Page>
  );
}

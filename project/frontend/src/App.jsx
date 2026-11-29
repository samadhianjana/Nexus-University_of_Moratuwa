import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import ScenarioControls from "./components/ScenarioControls.jsx";
import EventFeed from "./components/EventFeed.jsx";
import MetricsSummary from "./components/MetricsSummary.jsx";
import ApprovalQueue from "./components/ApprovalQueue.jsx";
import BenchmarkPage from "./components/BenchmarkPage.jsx";
import RunHistory from "./components/RunHistory.jsx";

const TABS = ["Live recovery", "Approvals", "History", "Benchmark"];

export default function App() {
  const [tab, setTab] = useState(TABS[0]);
  const [runId, setRunId] = useState(null);
  const [events, setEvents] = useState([]);
  const [run, setRun] = useState(null);
  const [backendOk, setBackendOk] = useState(null);
  const [startError, setStartError] = useState(null);
  const [closeStream, setCloseStream] = useState(null);

  useEffect(() => {
    api.health().then(() => setBackendOk(true)).catch(() => setBackendOk(false));
  }, []);

  const refreshRun = useCallback(async (id) => setRun(await api.getRun(id)), []);

  // Fetch the result once the stream ends. If it ended early (the stream broke), keep polling
  // until the run is finished, so the outcome panel never stays on "in progress".
  const finishRun = useCallback(async (id) => {
    for (let i = 0; i < 120; i++) {
      const r = await api.getRun(id).catch(() => null);
      if (r) setRun(r);
      if (r && !["created", "running"].includes(r.status)) return;
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  }, []);

  const startRun = async (options) => {
    closeStream?.();
    setStartError(null);
    setEvents([]);
    setRun(null);
    try {
      const { run_id } = await api.startRun(options);
      setRunId(run_id);
      setCloseStream(() =>
        api.streamEvents(
          run_id,
          (msg) => setEvents((prev) => [...prev, msg]),
          () => finishRun(run_id)
        )
      );
    } catch (e) {
      setStartError(e.message); // e.g. real flights chosen but the BTS file has not been downloaded
    }
  };

  // Open a stored run: its metrics from the database and its message log from the stored trace.
  const openRun = async (id) => {
    closeStream?.();
    setStartError(null);
    setRunId(id);
    setRun(await api.getRun(id));
    setEvents(await api.trace(id).catch(() => []));
    setTab("Live recovery");
  };

  return (
    <div className="app">
      <header>
        <div>
          <h1>FlightRescue Exchange</h1>
          <span className="sim-badge">Simulation: no live inventory, PNR, GDS or personal data</span>
        </div>
        <nav>
          {TABS.map((t) => (
            <button key={t} className={t === tab ? "active" : ""} onClick={() => setTab(t)}>
              {t}
            </button>
          ))}
        </nav>
      </header>

      {backendOk === false && (
        <div className="error">Backend not reachable. Start it with <code>python main.py serve</code>.</div>
      )}

      {tab === "Live recovery" && (
        <main className="grid">
          <section className="panel">
            <ScenarioControls onStart={startRun} error={startError} />
            <MetricsSummary run={run} runId={runId} />
          </section>
          <section className="panel">
            <EventFeed events={events} />
          </section>
        </main>
      )}

      {tab === "Approvals" && (
        <main className="panel">
          <ApprovalQueue runId={runId} onDecision={() => runId && refreshRun(runId)} />
        </main>
      )}

      {tab === "History" && (
        <main className="panel">
          <RunHistory onOpen={openRun} />
        </main>
      )}

      {tab === "Benchmark" && (
        <main className="panel">
          <BenchmarkPage />
        </main>
      )}
    </div>
  );
}

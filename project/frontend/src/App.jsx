import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import ScenarioControls from "./components/ScenarioControls.jsx";
import EventFeed from "./components/EventFeed.jsx";
import MetricsSummary from "./components/MetricsSummary.jsx";
import ApprovalQueue from "./components/ApprovalQueue.jsx";
import BenchmarkPage from "./components/BenchmarkPage.jsx";

const TABS = ["Live recovery", "Approvals", "Benchmark"];

export default function App() {
  const [tab, setTab] = useState(TABS[0]);
  const [runId, setRunId] = useState(null);
  const [events, setEvents] = useState([]);
  const [run, setRun] = useState(null);
  const [backendOk, setBackendOk] = useState(null);

  useEffect(() => {
    api.health().then(() => setBackendOk(true)).catch(() => setBackendOk(false));
  }, []);

  const refreshRun = useCallback(async (id) => setRun(await api.getRun(id)), []);

  const startRun = async (options) => {
    setEvents([]);
    setRun(null);
    const { run_id } = await api.startRun(options);
    setRunId(run_id);
    api.streamEvents(
      run_id,
      (msg) => setEvents((prev) => [...prev, msg]),
      () => refreshRun(run_id)
    );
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
            <ScenarioControls onStart={startRun} />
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

      {tab === "Benchmark" && (
        <main className="panel">
          <BenchmarkPage />
        </main>
      )}
    </div>
  );
}

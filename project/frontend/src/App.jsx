import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import ScenarioControls from "./components/ScenarioControls.jsx";
import EventFeed from "./components/EventFeed.jsx";
import RecoveryReplay from "./components/RecoveryReplay.jsx";
import MetricsSummary from "./components/MetricsSummary.jsx";
import ApprovalQueue from "./components/ApprovalQueue.jsx";
import BenchmarkPage from "./components/BenchmarkPage.jsx";
import RunHistory from "./components/RunHistory.jsx";
import Icon from "./components/Icon.jsx";

const TABS = [
  { id: "live", label: "Live recovery", icon: "radar" },
  { id: "approvals", label: "Approvals", icon: "shield" },
  { id: "history", label: "History", icon: "clock" },
  { id: "benchmark", label: "Benchmark", icon: "chart" },
];

const HEADS = {
  live: ["Live recovery", "Cancel a flight and watch airline, passenger and airport agents negotiate the rebooking."],
  approvals: ["Controller approvals", "Plans above the cost threshold, and every group split, wait here for an operations controller."],
  history: ["Run history", "Every run is stored in the results database and survives a server restart."],
  benchmark: ["Benchmark", "The federated exchange against central planners on the same seeds, with 95% intervals."],
};

export default function App() {
  const [tab, setTab] = useState("live");
  const [runId, setRunId] = useState(null);
  const [events, setEvents] = useState([]);
  const [run, setRun] = useState(null);
  const [backendOk, setBackendOk] = useState(null);
  const [startError, setStartError] = useState(null);
  const [closeStream, setCloseStream] = useState(null);
  const [pending, setPending] = useState(0);
  const [view, setView] = useState("visual");

  useEffect(() => {
    api.health().then(() => setBackendOk(true)).catch(() => setBackendOk(false));
  }, []);

  const refreshPending = useCallback(async (id) => {
    if (!id) return setPending(0);
    const list = await api.approvals(id).catch(() => []);
    setPending(list.filter((a) => a.status === "pending").length);
  }, []);

  const refreshRun = useCallback(
    async (id) => {
      setRun(await api.getRun(id));
      refreshPending(id);
    },
    [refreshPending]
  );

  // Fetch the result once the stream ends. If it ended early (the stream broke), keep polling
  // until the run is finished, so the outcome panel never stays on "in progress".
  const finishRun = useCallback(
    async (id) => {
      for (let i = 0; i < 120; i++) {
        const r = await api.getRun(id).catch(() => null);
        if (r) setRun(r);
        if (r && !["created", "running"].includes(r.status)) break;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      refreshPending(id);
    },
    [refreshPending]
  );

  const startRun = async (options) => {
    closeStream?.();
    setStartError(null);
    setEvents([]);
    setRun(null);
    setPending(0);
    try {
      const { run_id } = await api.startRun(options);
      setRunId(run_id);
      // Open the stream here, not inside a state updater: React may call an updater twice (StrictMode), which
      // opened two streams and showed every message twice. Messages are also de-duplicated by sequence number.
      const close = api.streamEvents(
        run_id,
        (msg) => setEvents((prev) => (prev.length && prev[prev.length - 1].seq >= msg.seq ? prev : [...prev, msg])),
        () => finishRun(run_id)
      );
      setCloseStream(() => close);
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
    refreshPending(id);
    setTab("live");
  };

  const [title, subtitle] = HEADS[tab];

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <div className="brand-mark">
              <Icon name="plane" size={18} />
            </div>
            <div>
              <div className="brand-name">FlightRescue Exchange</div>
              <div className="brand-sub">Disruption recovery console</div>
            </div>
          </div>
          <nav className="tabs" role="tablist" aria-label="Sections">
            {TABS.map((t) => (
              <button
                key={t.id}
                role="tab"
                aria-selected={t.id === tab}
                className="tab"
                onClick={() => setTab(t.id)}
              >
                <Icon name={t.icon} size={16} />
                {t.label}
                {t.id === "approvals" && pending > 0 && (
                  <span className="count" aria-label={`${pending} pending`}>
                    {pending}
                  </span>
                )}
              </button>
            ))}
          </nav>
          <div className="topbar-status">
            <span className="pill-sim" title="No live inventory, PNR, GDS or personal data">
              Simulation only
            </span>
            <span className="conn">
              <span className={`dot ${backendOk === null ? "" : backendOk ? "ok" : "down"}`} />
              <span className="conn-text">{backendOk === null ? "Connecting" : backendOk ? "API connected" : "API offline"}</span>
            </span>
          </div>
        </div>
      </header>

      <div className="page">
        <div className="page-head">
          <div>
            <h1>{title}</h1>
            <p>{subtitle}</p>
          </div>
        </div>

        {backendOk === false && (
          <div className="alert error" role="alert">
            <Icon name="alert" />
            <span>
              Backend not reachable. Start it with <code>python main.py serve</code>.
            </span>
          </div>
        )}

        {tab === "live" && (
          <div className="layout-live">
            <ScenarioControls onStart={startRun} error={startError} />
            <div className="stack">
              <MetricsSummary run={run} runId={runId} pending={pending} onReview={() => setTab("approvals")} />
              <div className="view-switch" role="tablist" aria-label="How to show the negotiation">
                <button role="tab" aria-selected={view === "visual"} onClick={() => setView("visual")}>
                  <Icon name="radar" size={15} />
                  Step-by-step replay
                </button>
                <button role="tab" aria-selected={view === "log"} onClick={() => setView("log")}>
                  <Icon name="list" size={15} />
                  Message log
                </button>
              </div>
              <div hidden={view !== "visual"}>
                <RecoveryReplay events={events} />
              </div>
              <div hidden={view !== "log"}>
                <EventFeed events={events} />
              </div>
            </div>
          </div>
        )}

        {tab === "approvals" && <ApprovalQueue runId={runId} onDecision={() => runId && refreshRun(runId)} />}
        {tab === "history" && <RunHistory onOpen={openRun} currentRun={runId} />}
        {tab === "benchmark" && <BenchmarkPage />}
      </div>
    </>
  );
}

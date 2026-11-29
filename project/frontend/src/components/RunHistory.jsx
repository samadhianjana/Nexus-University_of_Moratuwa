import { useEffect, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";

const when = (t) => (t ? new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");
const STATUS_CHIP = { finished: "good", running: "info", created: "info", failed: "bad" };

export default function RunHistory({ onOpen, currentRun }) {
  const [runs, setRuns] = useState(null);
  const [error, setError] = useState(null);

  const load = () =>
    api
      .listRuns(100)
      .then((r) => {
        setRuns(r);
        setError(null);
      })
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
  }, []);

  const remove = async (id) => {
    if (!window.confirm(`Delete run ${id} and its results? This cannot be undone.`)) return;
    try {
      await api.deleteRun(id);
    } catch (e) {
      setError(e.message);
    }
    load();
  };

  return (
    <section className="card" aria-labelledby="history-title">
      <div className="card-head">
        <div className="title">
          <Icon name="clock" />
          <h2 id="history-title">Stored runs</h2>
          {runs && <span className="chip">{runs.length}</span>}
        </div>
        <button className="sm" onClick={load}>
          <Icon name="refresh" size={14} />
          Refresh
        </button>
      </div>
      {error && (
        <div className="card-alert">
          <div className="alert error" role="alert">
            <Icon name="alert" />
            <span>{error}</span>
          </div>
        </div>
      )}
      {runs && runs.length === 0 && (
        <div className="empty">
          <Icon name="inbox" size={32} />
          <strong>No runs yet</strong>
          <span>Start one in Live recovery.</span>
        </div>
      )}
      {runs && runs.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Started</th>
                <th>Status</th>
                <th className="num">Seed</th>
                <th className="num">Passengers</th>
                <th className="num">Recovered</th>
                <th className="num">Stranded</th>
                <th className="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.run_id} className={r.run_id === currentRun ? "highlight" : ""}>
                  <td className="mono">{r.run_id}</td>
                  <td>{when(r.created_at)}</td>
                  <td>
                    <span className={`chip ${STATUS_CHIP[r.status] || ""}`}>{r.status}</span>
                  </td>
                  <td className="num">{r.seed}</td>
                  <td className="num">{r.passengers}</td>
                  <td className="num">{r.metrics?.recovered_pct != null ? `${r.metrics.recovered_pct.toFixed(1)}%` : "–"}</td>
                  <td className="num">{r.metrics?.passengers_stranded ?? "–"}</td>
                  <td className="actions">
                    <button className="sm primary" onClick={() => onOpen(r.run_id)}>
                      <Icon name="open" size={14} />
                      Open
                    </button>
                    <a className="btn sm" href={api.traceUrl(r.run_id)} download>
                      <Icon name="download" size={14} />
                      Trace
                    </a>
                    <button className="sm danger" onClick={() => remove(r.run_id)} aria-label={`Delete run ${r.run_id}`}>
                      <Icon name="trash" size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

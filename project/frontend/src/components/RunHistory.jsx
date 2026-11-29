import { useEffect, useState } from "react";
import { api } from "../api.js";

const when = (t) => (t ? new Date(t * 1000).toLocaleString() : "");

export default function RunHistory({ onOpen }) {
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
    if (!window.confirm(`Delete run ${id} and its results?`)) return;
    try {
      await api.deleteRun(id);
    } catch (e) {
      setError(e.message);
    }
    load();
  };

  return (
    <div>
      <h2>Run history</h2>
      <p className="muted">Every run is stored in the results database and survives a server restart.</p>
      <button onClick={load}>Refresh</button>
      {error && <div className="error">{error}</div>}
      {runs && runs.length === 0 && <p className="muted">No runs yet. Start one in Live recovery.</p>}
      {runs && runs.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Run</th>
              <th>Started</th>
              <th>Status</th>
              <th>Seed</th>
              <th>Passengers</th>
              <th>Recovered</th>
              <th>Stranded</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.run_id}>
                <td>{r.run_id}</td>
                <td>{when(r.created_at)}</td>
                <td>{r.status}</td>
                <td>{r.seed}</td>
                <td>{r.passengers}</td>
                <td>{r.metrics?.recovered_pct != null ? `${r.metrics.recovered_pct}%` : "–"}</td>
                <td>{r.metrics?.passengers_stranded ?? "–"}</td>
                <td className="actions">
                  <button className="primary" onClick={() => onOpen(r.run_id)}>
                    Open
                  </button>{" "}
                  <a href={api.traceUrl(r.run_id)} download>
                    trace
                  </a>{" "}
                  <button onClick={() => remove(r.run_id)}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function ApprovalQueue({ runId, onDecision }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState(null);

  const load = () => runId && api.approvals(runId).then(setItems).catch((e) => setError(String(e)));
  useEffect(() => {
    load();
  }, [runId]);

  const decide = async (id, approve) => {
    await api.decide(runId, id, approve);
    await load();
    onDecision?.();
  };

  if (!runId) return <p className="muted">No run yet. Start one in Live recovery.</p>;

  return (
    <div>
      <h2>Human OCC approval queue</h2>
      {error && <div className="error">{error}</div>}
      {items.length === 0 && <p className="muted">Nothing escalated in this run.</p>}
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>PNR</th>
            <th>Reason</th>
            <th>Proposed itinerary</th>
            <th>Status</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {items.map((a) => (
            <tr key={a.approval_id}>
              <td>{a.approval_id}</td>
              <td>
                {a.pnr} ({a.context?.size} pax)
              </td>
              <td>{a.reason}</td>
              <td>{a.options.map((o) => o.flight_ids.join(" → ")).join(" | ")}</td>
              <td>{a.status}</td>
              <td>
                {a.status === "pending" && (
                  <>
                    <button className="primary" onClick={() => decide(a.approval_id, true)}>
                      Approve
                    </button>{" "}
                    <button onClick={() => decide(a.approval_id, false)}>Reject</button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

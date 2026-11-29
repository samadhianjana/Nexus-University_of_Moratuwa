import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function ApprovalQueue({ runId, onDecision }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState(null);
  const [edits, setEdits] = useState({}); // approval id -> flights typed by the controller

  const load = () => runId && api.approvals(runId).then(setItems).catch((e) => setError(String(e)));
  useEffect(() => {
    load();
  }, [runId]);

  const decide = async (id, approve) => {
    setError(null);
    try {
      await api.decide(runId, id, approve);
    } catch (e) {
      setError(e.message);
    }
    await load();
    onDecision?.();
  };

  // The controller replaces the proposed plan; the backend checks seats and rules and says why if it refuses.
  const modify = async (id) => {
    setError(null);
    const flights = (edits[id] || "").split(/[\s,>→]+/).filter(Boolean);
    try {
      await api.modify(runId, id, flights);
      setEdits({ ...edits, [id]: "" });
    } catch (e) {
      setError(`Plan not changed: ${e.message}`);
    }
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
                    <div className="modify">
                      <input
                        placeholder="other flights, e.g. UA201, UA305"
                        value={edits[a.approval_id] || ""}
                        onChange={(e) => setEdits({ ...edits, [a.approval_id]: e.target.value })}
                        aria-label={`replacement flights for ${a.approval_id}`}
                      />
                      <button onClick={() => modify(a.approval_id)} disabled={!(edits[a.approval_id] || "").trim()}>
                        Modify
                      </button>
                    </div>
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

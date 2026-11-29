import { useEffect, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";

const STATUS_CHIP = { pending: "human", approved: "good", rejected: "bad", modified: "info" };

function Plan({ options }) {
  return options.map((o, i) => (
    <div key={i} className="route">
      {o.size != null && <span className="chip">{o.size} pax</span>} {o.flight_ids.join(" → ")}
    </div>
  ));
}

export default function ApprovalQueue({ runId, onDecision }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState(null);
  const [edits, setEdits] = useState({}); // approval id -> flights typed by the controller
  const [busy, setBusy] = useState(null);

  const load = () => runId && api.approvals(runId).then(setItems).catch((e) => setError(String(e)));
  useEffect(() => {
    load();
  }, [runId]);

  const act = async (id, fn) => {
    setError(null);
    setBusy(id);
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
    await load();
    onDecision?.();
  };

  const decide = (id, approve) => act(id, () => api.decide(runId, id, approve));

  // The controller replaces the proposed plan; the backend checks seats and rules and says why if it refuses.
  const modify = (id) =>
    act(id, async () => {
      const flights = (edits[id] || "").split(/[\s,>→]+/).filter(Boolean);
      try {
        await api.modify(runId, id, flights);
        setEdits({ ...edits, [id]: "" });
      } catch (e) {
        throw new Error(`Plan not changed: ${e.message}`);
      }
    });

  if (!runId) {
    return (
      <div className="card">
        <div className="empty">
          <Icon name="shield" size={36} />
          <strong>No run selected</strong>
          <span>Start a recovery in Live recovery, or open one from History.</span>
        </div>
      </div>
    );
  }

  const pending = items.filter((a) => a.status === "pending").length;

  return (
    <section className="card" aria-labelledby="queue-title">
      <div className="card-head">
        <div className="title">
          <Icon name="shield" />
          <h2 id="queue-title">Escalated plans</h2>
          <span className="chip mono">run {runId}</span>
          {pending > 0 && <span className="chip human">{pending} pending</span>}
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
      {items.length === 0 ? (
        <div className="empty">
          <Icon name="inbox" size={32} />
          <strong>Nothing escalated</strong>
          <span>Every plan in this run was within the cost threshold.</span>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Request</th>
                <th>Group</th>
                <th>Reason</th>
                <th>Proposed plan</th>
                <th>Status</th>
                <th className="num">Decision</th>
              </tr>
            </thead>
            <tbody>
              {items.map((a) => (
                <tr key={a.approval_id}>
                  <td className="mono">{a.approval_id}</td>
                  <td>
                    <span className="mono">{a.pnr}</span>
                    <div className="muted">{a.context?.size} passengers</div>
                  </td>
                  <td>{a.reason}</td>
                  <td>
                    <Plan options={a.options} />
                  </td>
                  <td>
                    <span className={`chip ${STATUS_CHIP[a.status] || ""}`}>{a.status}</span>
                  </td>
                  <td className="actions">
                    {a.status === "pending" && (
                      <>
                        <button className="primary sm" disabled={busy === a.approval_id} onClick={() => decide(a.approval_id, true)}>
                          Approve
                        </button>
                        <button className="sm danger" disabled={busy === a.approval_id} onClick={() => decide(a.approval_id, false)}>
                          Reject
                        </button>
                        <div className="modify">
                          <input
                            type="text"
                            placeholder="Other flights, e.g. UA201 UA305"
                            value={edits[a.approval_id] || ""}
                            onChange={(e) => setEdits({ ...edits, [a.approval_id]: e.target.value })}
                            aria-label={`Replacement flights for ${a.approval_id}`}
                          />
                          <button
                            className="sm"
                            onClick={() => modify(a.approval_id)}
                            disabled={busy === a.approval_id || !(edits[a.approval_id] || "").trim()}
                          >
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
      )}
    </section>
  );
}

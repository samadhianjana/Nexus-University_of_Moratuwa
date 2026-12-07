import Icon from "./Icon.jsx";

const STATUS_CHIP = { finished: "good", running: "info", created: "info", failed: "bad" };
const SEGMENTS = [
  ["passengers_rebooked", "Rebooked", "rebooked"],
  ["passengers_refund", "Refund", "refund"],
  ["passengers_pending_approval", "Awaiting approval", "pending"],
  ["passengers_stranded", "Stranded", "stranded"],
  ["passengers_waitlisted", "Waitlisted", "waitlisted"],
];
// Waitlisted passengers exist only after mass cancellations (weather mode): hide the segment otherwise.
const segmentsOf = (m) => SEGMENTS.filter(([k]) => k !== "passengers_waitlisted" || m[k]);

const num = (v, d = 0) => (v == null || Number.isNaN(Number(v)) ? "–" : Number(v).toFixed(d));

export default function MetricsSummary({ run, runId, pending = 0, onReview }) {
  if (!runId) {
    return (
      <div className="card">
        <div className="empty">
          <Icon name="radar" size={36} />
          <strong>No recovery running</strong>
          <span>Set up a scenario and cancel the flight to start a negotiation.</span>
        </div>
      </div>
    );
  }

  const m = run?.metrics || {};
  const status = run?.status || "running";
  const total = m.passengers_total || 0;
  const violations = m.hard_constraint_violations;

  return (
    <section aria-label="Outcome">
      <div className="section-head">
        <div className="title">
          <Icon name="chart" />
          <h2>Outcome</h2>
          <span className="chip mono">run {runId}</span>
          <span className={`chip ${STATUS_CHIP[status] || ""}`}>{status === "running" || !run ? "in progress" : status}</span>
        </div>
        {pending > 0 && (
          <button className="primary sm" onClick={onReview}>
            <Icon name="shield" size={14} />
            Review {pending} approval{pending > 1 ? "s" : ""}
          </button>
        )}
      </div>

      <div className="kpis">
        <div className="kpi lead">
          <div className="label">Passengers recovered</div>
          <div className="value">
            {num(m.recovered_pct, 1)}
            <small>%</small>
          </div>
          <div className="bar" aria-hidden="true">
            {segmentsOf(m).map(([k, , cls]) => (
              <span key={k} className={cls} style={{ width: total ? `${(100 * (m[k] || 0)) / total}%` : 0 }} />
            ))}
          </div>
          <div className="legend">
            {segmentsOf(m).map(([k, label, cls]) => (
              <span key={k}>
                <i className={cls} />
                {label} {num(m[k])}
              </span>
            ))}
          </div>
        </div>
        <div className="kpi">
          <div className="label">Mean delay</div>
          <div className="value">
            {num(m.mean_delay_minutes)}
            <small> min</small>
          </div>
          <div className="sub">P95 {num(m.p95_delay_minutes)} min</div>
        </div>
        <div className="kpi">
          <div className="label">Transfer cost</div>
          <div className="value">{m.total_cost == null ? "–" : Math.round(m.total_cost).toLocaleString()}</div>
          <div className="sub">{num(m.connections)} connections</div>
        </div>
        <div className="kpi" title="Direct: one flight. One stop: one change of plane at a hub (never more). Tight: within 30 min of the hub's minimum connection time.">
          <div className="label">Direct / one stop</div>
          <div className="value">
            {num(m.passengers_direct)}
            <small> / {num(m.passengers_one_stop)}</small>
          </div>
          <div className="sub">
            {m.direct_share_pct == null
              ? "passengers rebooked"
              : `${m.direct_share_pct}% direct · ${m.passengers_tight_connection ?? 0} on a tight connection`}
          </div>
        </div>
        <div className={`kpi ${violations > 0 ? "bad" : violations === 0 ? "good" : ""}`}>
          <div className="label">Rule violations</div>
          <div className="value">{num(violations)}</div>
          <div className="sub">checked by the verifier</div>
        </div>
        <div className="kpi">
          <div className="label">Messages</div>
          <div className="value">{num(m.messages_exchanged)}</div>
          <div className="sub">{num(m.groups_split)} groups split</div>
        </div>
      </div>
    </section>
  );
}

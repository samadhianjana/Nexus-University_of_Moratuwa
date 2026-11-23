const TILES = [
  ["passengers_rebooked", "Rebooked"],
  ["passengers_refund", "Refund"],
  ["passengers_pending_approval", "Awaiting approval"],
  ["passengers_stranded", "Stranded"],
  ["mean_delay_minutes", "Mean delay (min)"],
  ["p95_delay_minutes", "P95 delay (min)"],
  ["hard_constraint_violations", "Constraint violations"],
  ["messages_exchanged", "Messages"],
];

export default function MetricsSummary({ run, runId }) {
  if (!runId) return <p className="muted">Start a scenario to see results.</p>;
  if (!run) return <p className="muted">Run {runId} in progress…</p>;
  const m = run.metrics || {};
  return (
    <div>
      <h2>Outcome: run {runId}</h2>
      <div className="tiles">
        {TILES.map(([k, label]) => (
          <div key={k} className="tile">
            <div className="value">{m[k] ?? "–"}</div>
            <div className="label">{label}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";

// Plotly is large, so it is loaded only when the benchmark chart is drawn.
const loadPlotly = () => import("plotly.js-dist-min").then((m) => m.default);

const COLOURS = {
  flightrescue: "#2563eb",
  oracle: "#15803d",
  single_agent: "#7c3aed",
  fifo: "#6b7280",
  stale_central: "#b91c1c",
  airlines_alone: "#d97706",
};
const ORDER = ["flightrescue", "oracle", "single_agent", "airlines_alone", "fifo", "stale_central"];
const byOrder = (a, b) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99) || a.localeCompare(b);

const METRICS = [
  ["mean_delay_minutes", "Mean delay (min)"],
  ["total_cost", "Total cost"],
  ["delay_gini", "Delay inequality (Gini)"],
  ["messages_exchanged", "Messages"],
  ["inventory_revealed_pct", "Inventory revealed (%)"],
  ["passengers_replanned", "Passengers replanned"],
  ["partner_surplus", "Partner airline surplus"],
];

const fmt = (v, d = 2) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d));

export default function BenchmarkPage() {
  const [data, setData] = useState(null);
  const [scenario, setScenario] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const chartRef = useRef(null);

  const load = async () => {
    try {
      const d = await api.latestBenchmark();
      setData(d);
      setError(null);
      setScenario((cur) => (cur && d.by_scenario?.[cur] ? cur : Object.keys(d.by_scenario || {})[0] || ""));
    } catch (e) {
      setError(e.message);
    }
  };
  useEffect(() => {
    load();
  }, []);

  const run = async () => {
    setLoading(true);
    try {
      await api.benchmark(5, 90); // stored in the database, then shown like any other result
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const scenarios = Object.keys(data?.by_scenario || {});
  const summary = data?.by_scenario?.[scenario] || {};
  const methods = Object.keys(summary).sort(byOrder);

  useEffect(() => {
    if (!methods.length || !chartRef.current) return;
    const s = methods.map((m) => summary[m]);
    loadPlotly().then((Plotly) =>
      Plotly.react(
        chartRef.current,
        [
          {
            type: "bar",
            x: methods,
            y: s.map((v) => v.mean),
            error_y: {
              type: "data",
              symmetric: false,
              array: s.map((v) => v.ci_high - v.mean),
              arrayminus: s.map((v) => v.mean - v.ci_low),
              visible: true,
            },
            marker: { color: methods.map((m) => COLOURS[m] || "#92400e") },
          },
        ],
        {
          title: `Passengers recovered (%), ${scenario}: mean with 95% bootstrap interval`,
          yaxis: { range: [0, 100] },
          margin: { t: 48, l: 48, r: 16, b: 120 },
        },
        { displayModeBar: false, responsive: true }
      )
    );
  }, [data, scenario]);

  // Means of other metrics for the chosen scenario, from the stored rows.
  const other = useMemo(() => {
    const rows = (data?.rows || []).filter((r) => r.scenario === scenario);
    return methods.map((m) => {
      const mine = rows.filter((r) => r.method === m);
      const mean = (k) => (mine.length ? mine.reduce((a, r) => a + (r[k] ?? 0), 0) / mine.length : null);
      return [m, Object.fromEntries(METRICS.map(([k]) => [k, mean(k)]))];
    });
  }, [data, scenario]);

  const comparisons = data?.comparisons?.[scenario] || [];

  return (
    <div>
      <h2>Benchmark</h2>
      <p className="muted">
        Results come from the latest stored benchmark. The full matrix (all scenarios, 30 seeds, ablations) runs offline:{" "}
        <code>python main.py benchmark --matrix --ablations</code>. The button below runs a quick one (5 seeds, 90 passengers).
      </p>
      <button className="primary" onClick={run} disabled={loading}>
        {loading ? "Running…" : "Run quick benchmark"}
      </button>
      {error && <div className="error">{error}</div>}
      {data && scenarios.length === 0 && <p className="muted">No stored benchmark yet.</p>}

      {scenarios.length > 0 && (
        <>
          <div className="scenario-pick">
            <label htmlFor="scenario">Scenario</label>
            <select id="scenario" value={scenario} onChange={(e) => setScenario(e.target.value)}>
              {scenarios.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            <span className="muted">{(data.rows || []).filter((r) => r.scenario === scenario && r.method === "flightrescue").length} seeds</span>
          </div>
          <div ref={chartRef} className="chart" />

          <h3>Other measures (mean over seeds)</h3>
          <table>
            <thead>
              <tr>
                <th>Method</th>
                {METRICS.map(([k, label]) => (
                  <th key={k} className="num">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {other.map(([m, vals]) => (
                <tr key={m}>
                  <td>{m}</td>
                  {METRICS.map(([k]) => (
                    <td key={k} className="num">
                      {fmt(vals[k], k === "delay_gini" ? 3 : 1)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>

          {comparisons.length > 0 && (
            <>
              <h3>flightrescue against each method (recovered %, paired by seed)</h3>
              <table>
                <thead>
                  <tr>
                    <th>Compared with</th>
                    <th className="num">Seeds</th>
                    <th className="num">Mean difference</th>
                    <th className="num">95% interval</th>
                    <th className="num">p</th>
                    <th className="num">p (Holm)</th>
                  </tr>
                </thead>
                <tbody>
                  {comparisons.map((c) => (
                    <tr key={c.b}>
                      <td>{c.b}</td>
                      <td className="num">{c.pairs}</td>
                      <td className="num">{fmt(c.mean_diff)}</td>
                      <td className="num">
                        [{fmt(c.ci_low)}, {fmt(c.ci_high)}]
                      </td>
                      <td className="num">{fmt(c.p_value, 4)}</td>
                      <td className={`num ${c.p_value_holm < 0.05 ? "sig" : ""}`}>{fmt(c.p_value_holm, 4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="muted">
                A positive difference means flightrescue recovered more passengers. Intervals are paired bootstrap; p is a
                paired permutation test, adjusted for the number of comparisons (Holm).
              </p>
            </>
          )}
        </>
      )}
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";

// Plotly is large, so it is loaded only when the benchmark chart is drawn.
const loadPlotly = () => import("plotly.js-dist-min").then((m) => m.default);

// The federated system is the one accent; baselines are navy and neutral greys; the stale planner is coral.
const COLOURS = {
  flightrescue: "#0284c7",
  oracle: "#0a2540",
  single_agent: "#475569",
  airlines_alone: "#64748b",
  fifo: "#94a3b8",
  stale_central: "#c9442a",
  stale_central_retry: "#e27a63",
  single_agent_informed: "#94a3b8",
};
const NAMES = {
  flightrescue: "FlightRescue",
  oracle: "Oracle (full info)",
  single_agent: "Single agent",
  single_agent_informed: "Single agent (informed)",
  airlines_alone: "Airlines alone",
  fifo: "FIFO",
  stale_central: "Stale central",
  stale_central_retry: "Stale central + retry",
  flightrescue_no_negotiation: "FR, no negotiation",
  flightrescue_no_passengers: "FR, no passenger agents",
  flightrescue_no_negotiation_no_passengers: "FR, neither",
  flightrescue_no_verifier_no_passengers: "FR, no verifier",
};
const name = (m) => NAMES[m] || m.replace(/_/g, " ");
const ORDER = [
  "flightrescue",
  "oracle",
  "single_agent",
  "single_agent_informed",
  "airlines_alone",
  "fifo",
  "stale_central",
  "stale_central_retry",
];
const byOrder = (a, b) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99) || a.localeCompare(b);

const METRICS = [
  ["mean_delay_minutes", "Mean delay (min)", 0],
  ["total_cost", "Transfer cost", 0],
  ["inventory_revealed_pct", "Inventory revealed (%)", 1],
  ["passengers_replanned", "Replanned", 1],
  ["partner_surplus", "Partner surplus", 0],
  ["delay_gini", "Delay Gini", 3],
  ["messages_exchanged", "Messages", 0],
];

const fmt = (v, d = 2) =>
  v == null || Number.isNaN(v) ? "–" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });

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
  const seeds = (data?.rows || []).filter((r) => r.scenario === scenario && r.method === "flightrescue").length;

  useEffect(() => {
    if (!methods.length || !chartRef.current) return;
    const s = methods.map((m) => summary[m]);
    loadPlotly().then((Plotly) =>
      Plotly.react(
        chartRef.current,
        [
          {
            type: "bar",
            x: methods.map(name),
            y: s.map((v) => v.mean),
            hovertemplate: "%{x}<br>%{y:.1f}% recovered<extra></extra>",
            error_y: {
              type: "data",
              symmetric: false,
              array: s.map((v) => v.ci_high - v.mean),
              arrayminus: s.map((v) => v.mean - v.ci_low),
              visible: true,
              color: "#334155",
              thickness: 1.25,
              width: 4,
            },
            marker: { color: methods.map((m) => COLOURS[m] || "#b6c6da") },
          },
        ],
        {
          font: { family: "Fira Sans, system-ui, sans-serif", size: 12, color: "#334155" },
          paper_bgcolor: "#ffffff",
          plot_bgcolor: "#ffffff",
          yaxis: {
            range: [0, 108],
            title: { text: "Passengers recovered (%)", standoff: 8 },
            gridcolor: "#e2e8f0",
            zeroline: false,
            ticksuffix: "%",
          },
          xaxis: { tickangle: -30, automargin: true },
          bargap: 0.35,
          margin: { t: 16, l: 64, r: 16, b: 24 },
          hoverlabel: { bgcolor: "#0a2540", font: { color: "#ffffff", family: "Fira Sans" } },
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
    <div className="stack">
      <section className="card">
        <div className="card-head">
          <div className="toolbar">
            <label className="field-label" htmlFor="scenario">
              Scenario
            </label>
            <select id="scenario" value={scenario} onChange={(e) => setScenario(e.target.value)} disabled={!scenarios.length}>
              {scenarios.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            {scenarios.length > 0 && <span className="chip">{seeds} seeds</span>}
          </div>
          <button className="primary sm" onClick={run} disabled={loading}>
            <Icon name={loading ? "refresh" : "play"} size={14} />
            {loading ? "Running…" : "Run quick benchmark"}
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
        {data && scenarios.length === 0 && (
          <div className="empty">
            <Icon name="chart" size={36} />
            <strong>No stored benchmark yet</strong>
            <span>
              Run a quick one here, or the full matrix offline: <code>python main.py benchmark --matrix --ablations</code>
            </span>
          </div>
        )}
        {scenarios.length > 0 && (
          <>
            <div className="card-body">
              <h3>Passengers recovered: mean with 95% bootstrap interval</h3>
              <div ref={chartRef} className="chart" role="img" aria-label={`Passengers recovered by method, ${scenario}`} />
            </div>
            <p className="note">
              The quick run uses 5 seeds at 90 passengers. The full matrix (every scenario, 30 seeds, ablations) runs
              offline with <code>python main.py benchmark --matrix --ablations</code>.
            </p>
          </>
        )}
      </section>

      {scenarios.length > 0 && (
        <section className="card" aria-labelledby="measures-title">
          <div className="card-head">
            <div className="title">
              <Icon name="list" />
              <h2 id="measures-title">All measures</h2>
              <span className="muted">mean over seeds</span>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Method</th>
                  <th className="num">Recovered (%)</th>
                  <th className="num">95% interval</th>
                  {METRICS.map(([k, label]) => (
                    <th key={k} className="num">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {other.map(([m, vals]) => (
                  <tr key={m} className={m === "flightrescue" ? "highlight" : ""}>
                    <td>{name(m)}</td>
                    <td className="num">{fmt(summary[m]?.mean, 1)}</td>
                    <td className="num">
                      [{fmt(summary[m]?.ci_low, 1)}, {fmt(summary[m]?.ci_high, 1)}]
                    </td>
                    {METRICS.map(([k, , d]) => (
                      <td key={k} className="num">
                        {fmt(vals[k], d)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {comparisons.length > 0 && (
        <section className="card" aria-labelledby="cmp-title">
          <div className="card-head">
            <div className="title">
              <Icon name="chart" />
              <h2 id="cmp-title">FlightRescue against each method</h2>
              <span className="muted">recovered %, paired by seed</span>
            </div>
          </div>
          <div className="table-wrap">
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
                    <td>{name(c.b)}</td>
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
          </div>
          <p className="note">
            A positive difference means FlightRescue recovered more passengers. Intervals are paired bootstrap; p is a paired
            permutation test, adjusted for the number of comparisons (Holm). Values in green are significant at 5%.
          </p>
        </section>
      )}
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";

// Plotly is large, so it is loaded only when the benchmark chart is drawn.
const loadPlotly = () => import("plotly.js-dist-min").then((m) => m.default);

export default function BenchmarkPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const chartRef = useRef(null);

  const run = async () => {
    setLoading(true);
    try {
      setData(await api.benchmark(5, 90));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!data || !chartRef.current) return;
    const methods = Object.keys(data.summary);
    const s = methods.map((m) => data.summary[m]);
    loadPlotly().then((Plotly) => Plotly.react(
      chartRef.current,
      [
        {
          type: "bar",
          x: methods,
          y: s.map((v) => v.mean),
          error_y: { type: "data", array: s.map((v) => v.ci_high - v.mean), visible: true },
          marker: { color: "#2563eb" },
        },
      ],
      {
        title: "Passengers recovered (%), mean with 95% interval",
        yaxis: { range: [0, 100] },
        margin: { t: 48, l: 48, r: 16, b: 40 },
      },
      { displayModeBar: false, responsive: true }
    ));
  }, [data]);

  return (
    <div>
      <h2>Benchmark</h2>
      <p className="muted">
        Quick run over 5 seeds. The full matrix (30 seeds, all scenarios and ablations) runs offline with{" "}
        <code>python main.py benchmark</code>. Oracle, single-agent and stale-data baselines are still TODO.
      </p>
      <button className="primary" onClick={run} disabled={loading}>
        {loading ? "Running…" : "Run benchmark"}
      </button>
      <div ref={chartRef} className="chart" />
    </div>
  );
}

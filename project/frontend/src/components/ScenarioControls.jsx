import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function ScenarioControls({ onStart }) {
  const [presets, setPresets] = useState({});
  const [form, setForm] = useState({
    seed: 42,
    passengers: 90,
    high_load: false,
    second_disruption: false,
    failed_airline: "",
    weights_preset: "passenger_first",
  });

  useEffect(() => {
    api.weightPresets().then(setPresets).catch(() => {});
  }, []);

  const set = (k) => (e) =>
    setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = (e) => {
    e.preventDefault();
    onStart({
      ...form,
      seed: Number(form.seed),
      passengers: Number(form.passengers),
      failed_airline: form.failed_airline || null,
    });
  };

  return (
    <form className="controls" onSubmit={submit}>
      <h2>Scenario</h2>
      <label>
        Seed <input type="number" value={form.seed} onChange={set("seed")} />
      </label>
      <label>
        Disrupted passengers
        <select value={form.passengers} onChange={set("passengers")}>
          {[30, 90, 250, 500].map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </label>
      <label>
        Objective weights
        <select value={form.weights_preset} onChange={set("weights_preset")}>
          {Object.keys(presets).map((p) => (
            <option key={p} value={p}>
              {p.replace("_", " ")}
            </option>
          ))}
        </select>
      </label>
      <label>
        Failed partner agent
        <select value={form.failed_airline} onChange={set("failed_airline")}>
          <option value="">none</option>
          <option value="UA">UA</option>
          <option value="WN">WN</option>
        </select>
      </label>
      <label className="check">
        <input type="checkbox" checked={form.high_load} onChange={set("high_load")} /> High-load network
      </label>
      <label className="check">
        <input type="checkbox" checked={form.second_disruption} onChange={set("second_disruption")} /> Second
        disruption during recovery
      </label>
      <button type="submit" className="primary">
        Cancel AA100 ORD→SFO and recover
      </button>
    </form>
  );
}

import { useEffect, useState } from "react";
import { api } from "../api.js";

const INITIAL = {
  seed: 42,
  passengers: 90,
  high_load: false,
  data_source: "synthetic",
  weights_preset: "passenger_first",
  priority: "default",
  cancellations: 1,
  seat_loss_events: 0,
  failed_airline: "",
  failed_airline_round: 1,
  failed_passengers_pct: 0,
  message_loss_pct: 0,
  message_delay_seconds: 0,
  economy_seat_cap: "",
  economy_price_cap: "",
  hub_cancellations: 1,
  outage_minutes: 0,
  market_sales_pct: 0,
  matching: "optimal",
  reserve_release: true,
  vouchers: true,
  group_splitting: true,
};

const orNull = (v) => (v === "" || v == null ? null : Number(v));

export default function ScenarioControls({ onStart, error }) {
  const [presets, setPresets] = useState({});
  const [form, setForm] = useState(INITIAL);

  useEffect(() => {
    api.weightPresets().then(setPresets).catch(() => {});
  }, []);

  const set = (k) => (e) =>
    setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = (e) => {
    e.preventDefault();
    onStart({
      seed: Number(form.seed),
      passengers: Number(form.passengers),
      high_load: form.high_load,
      data_source: form.data_source,
      weights_preset: form.weights_preset,
      priority: form.priority,
      cancellations: Number(form.cancellations),
      seat_loss_events: Number(form.seat_loss_events),
      failed_airline: form.failed_airline || null,
      failed_airline_round: Number(form.failed_airline_round),
      failed_passenger_fraction: Number(form.failed_passengers_pct) / 100,
      message_loss_probability: Number(form.message_loss_pct) / 100,
      message_delay_seconds: Number(form.message_delay_seconds),
      economy_seat_cap: orNull(form.economy_seat_cap),
      economy_price_cap: orNull(form.economy_price_cap),
      hub_cancellations: Number(form.hub_cancellations),
      outage_minutes: Number(form.outage_minutes),
      background_sales_per_minute: Number(form.market_sales_pct) / 100,
      matching: form.matching,
      reserve_release: form.reserve_release,
      vouchers: form.vouchers,
      group_splitting: form.group_splitting,
    });
  };

  // Real flights have their own carriers; the failed-airline choices cover both data sources.
  const carriers = form.data_source === "bts" ? ["UA", "AA", "AS"] : ["UA", "WN", "AA"];

  return (
    <form className="controls" onSubmit={submit}>
      <h2>Scenario</h2>
      {error && <div className="error">{error}</div>}
      <label>
        Flight data
        <select value={form.data_source} onChange={set("data_source")}>
          <option value="synthetic">synthetic network</option>
          <option value="bts">real BTS flights</option>
        </select>
      </label>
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
      <label className="check">
        <input type="checkbox" checked={form.high_load} onChange={set("high_load")} /> High-load network
      </label>

      <details>
        <summary>Disruptions and failures</summary>
        <label>
          Flights cancelled
          <select value={form.cancellations} onChange={set("cancellations")}>
            {[1, 2, 4].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <label>
          Airlines hit at once (hub-wide)
          <select value={form.hub_cancellations} onChange={set("hub_cancellations")}>
            {[1, 2, 3].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <label>
          Exchange down for (min)
          <input type="number" min="0" max="120" value={form.outage_minutes} onChange={set("outage_minutes")} />
        </label>
        <label>
          Seats sold meanwhile (% of capacity per min)
          <input type="number" min="0" max="5" step="0.1" value={form.market_sales_pct} onChange={set("market_sales_pct")} />
        </label>
        <label>
          Flights losing seats
          <select value={form.seat_loss_events} onChange={set("seat_loss_events")}>
            {[0, 1, 2, 3].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <label>
          Failed airline agent
          <select value={form.failed_airline} onChange={set("failed_airline")}>
            <option value="">none</option>
            {carriers.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <label>
          ...goes silent in round
          <select value={form.failed_airline_round} onChange={set("failed_airline_round")} disabled={!form.failed_airline}>
            {[1, 2, 3].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <label>
          Silent passenger agents (%)
          <input type="number" min="0" max="100" value={form.failed_passengers_pct} onChange={set("failed_passengers_pct")} />
        </label>
        <label>
          Lost messages (%)
          <input type="number" min="0" max="100" value={form.message_loss_pct} onChange={set("message_loss_pct")} />
        </label>
        <label>
          Message delay (s)
          <input type="number" min="0" step="0.5" value={form.message_delay_seconds} onChange={set("message_delay_seconds")} />
        </label>
      </details>

      <details>
        <summary>Rules</summary>
        <label>
          Who picks seats first
          <select value={form.priority} onChange={set("priority")}>
            <option value="default">accessibility, deadline, size</option>
            <option value="largest_first">largest group</option>
            <option value="deadline_first">earliest deadline</option>
            <option value="fifo">booking order</option>
          </select>
        </label>
        <label>
          Matching each round
          <select value={form.matching} onChange={set("matching")}>
            <option value="optimal">optimal (CP-SAT)</option>
            <option value="greedy">greedy, priority order</option>
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={form.reserve_release} onChange={set("reserve_release")} /> Airlines may sell reserve seats at a premium
        </label>
        <label className="check">
          <input type="checkbox" checked={form.vouchers} onChange={set("vouchers")} /> Overnight compensation (passenger asks)
        </label>
        <label className="check">
          <input type="checkbox" checked={form.group_splitting} onChange={set("group_splitting")} /> Group splitting with consent
        </label>
        <label>
          Economy partner seat cap
          <input type="number" min="0" placeholder="no cap" value={form.economy_seat_cap} onChange={set("economy_seat_cap")} />
        </label>
        <label>
          Economy partner price cap
          <input type="number" min="0" placeholder="no cap" value={form.economy_price_cap} onChange={set("economy_price_cap")} />
        </label>
      </details>

      <button type="submit" className="primary">
        Cancel the flight and recover
      </button>
    </form>
  );
}

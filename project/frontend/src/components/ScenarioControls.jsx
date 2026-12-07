import { useEffect, useState } from "react";
import { api } from "../api.js";
import Icon from "./Icon.jsx";

const INITIAL = {
  seed: 42,
  passengers: 90,
  high_load: false,
  data_source: "synthetic",
  weights_preset: "passenger_first",
  priority: "default",
  cancellations: 1,
  seat_loss_events: 0,
  inbound_delay_events: 0,
  inbound_delay_minutes: 60,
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
  max_connections: 1,
  safe_connections: true,
  reserve_release: true,
  demand_feedback: false,
  vouchers: true,
  group_splitting: true,
  weather_pct: 0,
};

const orNull = (v) => (v === "" || v == null ? null : Number(v));
const titleCase = (s) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

function Section({ title, children, open = false }) {
  return (
    <details className="section" open={open}>
      <summary>
        {title}
        <Icon name="chevron" size={16} className="chev" />
      </summary>
      <div className="section-body">{children}</div>
    </details>
  );
}

function Field({ label, hint, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small className="hint">{hint}</small>}
    </label>
  );
}

export default function ScenarioControls({ onStart, error }) {
  const [presets, setPresets] = useState({});
  const [form, setForm] = useState(INITIAL);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.weightPresets().then(setPresets).catch(() => {});
  }, []);

  const set = (k) => (e) =>
    setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onStart({
        seed: Number(form.seed),
        passengers: Number(form.passengers),
        high_load: form.high_load,
        data_source: form.data_source,
        weights_preset: form.weights_preset,
        priority: form.priority,
        cancellations: Number(form.cancellations),
        seat_loss_events: Number(form.seat_loss_events),
        inbound_delay_events: Number(form.inbound_delay_events),
        inbound_delay_minutes: Number(form.inbound_delay_minutes),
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
        max_connections: Number(form.max_connections),
        safe_connections: form.safe_connections,
        reserve_release: form.reserve_release,
        demand_feedback: form.demand_feedback,
        vouchers: form.vouchers,
        group_splitting: form.group_splitting,
        weather_cancel_share: Number(form.weather_pct) / 100,
      });
    } finally {
      setBusy(false);
    }
  };

  // Real flights have their own carriers; the failed-airline choices cover both data sources.
  const carriers = form.data_source === "bts" ? ["UA", "AA", "AS"] : ["UA", "WN", "AA"];

  return (
    <form className="card" onSubmit={submit} aria-labelledby="scenario-title">
      <div className="card-head">
        <div className="title">
          <Icon name="plane" />
          <h2 id="scenario-title">Scenario</h2>
        </div>
        <span className="chip">seed {form.seed}</span>
      </div>
      <div className="card-body form">
        {error && (
          <div className="alert error" role="alert">
            <Icon name="alert" />
            <span>{error}</span>
          </div>
        )}
        <div className="row2">
          <Field label="Flight data">
            <select value={form.data_source} onChange={set("data_source")}>
              <option value="synthetic">Synthetic</option>
              <option value="bts">Real (BTS)</option>
            </select>
          </Field>
          <Field label="Seed">
            <input type="number" value={form.seed} onChange={set("seed")} />
          </Field>
        </div>
        <div className="row2">
          <Field label="Passengers">
            <select value={form.passengers} onChange={set("passengers")}>
              {[30, 90, 250, 500].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </Field>
          <Field label="Objective">
            <select value={form.weights_preset} onChange={set("weights_preset")}>
              {Object.keys(presets).map((p) => (
                <option key={p} value={p}>
                  {titleCase(p)}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <label className="check">
          <input type="checkbox" checked={form.high_load} onChange={set("high_load")} />
          High-load network (95% of seats sold)
        </label>

        <Section title="Disruptions and failures">
          <div className="row2">
            <Field label="Flights cancelled">
              <select value={form.cancellations} onChange={set("cancellations")}>
                {[1, 2, 4].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </Field>
            <Field label="Airlines hit at once">
              <select value={form.hub_cancellations} onChange={set("hub_cancellations")}>
                {[1, 2, 3].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </Field>
          </div>
          <div className="row2">
            <Field label="Flights losing seats">
              <select value={form.seat_loss_events} onChange={set("seat_loss_events")}>
                {[0, 1, 2, 3].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </Field>
            <Field label="Exchange down (min)">
              <input type="number" min="0" max="120" value={form.outage_minutes} onChange={set("outage_minutes")} />
            </Field>
          </div>
          <div className="row2">
            <Field label="Late first flights" hint="Booked first legs that land late after round 1; broken connections are replanned">
              <select value={form.inbound_delay_events} onChange={set("inbound_delay_events")}>
                {[0, 1, 2, 3].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </Field>
            <Field label="Minutes late">
              <input type="number" min="10" max="600" step="5" value={form.inbound_delay_minutes} onChange={set("inbound_delay_minutes")} disabled={!Number(form.inbound_delay_events)} />
            </Field>
          </div>
          <Field label="Seats sold meanwhile" hint="Share of each flight's capacity bought by other customers per minute (%)">
            <input type="number" min="0" max="5" step="0.1" value={form.market_sales_pct} onChange={set("market_sales_pct")} />
          </Field>
          <Field
            label="Weather cancels"
            hint="Share of today's hub departures cancelled by weather: tomorrow's flights open, unplaced groups are waitlisted, and recovery flights are added when it clears"
          >
            <select value={form.weather_pct} onChange={set("weather_pct")}>
              {[0, 50, 90].map((n) => (
                <option key={n} value={n}>
                  {n ? `${n}%` : "None"}
                </option>
              ))}
            </select>
          </Field>
          <div className="row2">
            <Field label="Failed airline">
              <select value={form.failed_airline} onChange={set("failed_airline")}>
                <option value="">None</option>
                {carriers.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </Field>
            <Field label="Silent from round">
              <select value={form.failed_airline_round} onChange={set("failed_airline_round")} disabled={!form.failed_airline}>
                {[1, 2, 3].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </Field>
          </div>
          <div className="row2">
            <Field label="Silent passengers (%)">
              <input type="number" min="0" max="100" value={form.failed_passengers_pct} onChange={set("failed_passengers_pct")} />
            </Field>
            <Field label="Lost messages (%)">
              <input type="number" min="0" max="100" value={form.message_loss_pct} onChange={set("message_loss_pct")} />
            </Field>
          </div>
          <Field label="Message delay (s)">
            <input type="number" min="0" step="0.5" value={form.message_delay_seconds} onChange={set("message_delay_seconds")} />
          </Field>
        </Section>

        <Section title="Negotiation rules">
          <Field label="Matching each round">
            <select value={form.matching} onChange={set("matching")}>
              <option value="optimal">Optimal assignment (CP-SAT)</option>
              <option value="greedy">Greedy, priority order</option>
            </select>
          </Field>
          <Field label="Alternatives offered" hint="Transit means one change of plane at a hub, with at least the hub's minimum connection time">
            <select value={form.max_connections} onChange={set("max_connections")}>
              <option value={1}>Direct and transit (one stop)</option>
              <option value={0}>Direct flights only</option>
            </select>
          </Field>
          <label className="check">
            <input type="checkbox" checked={form.safe_connections} onChange={set("safe_connections")} disabled={Number(form.max_connections) === 0} />
            Prefer connections with time to spare over tight ones
          </label>
          <Field label="Who picks seats first">
            <select value={form.priority} onChange={set("priority")}>
              <option value="default">Accessibility, deadline, size</option>
              <option value="largest_first">Largest group</option>
              <option value="deadline_first">Earliest deadline</option>
              <option value="fifo">Booking order</option>
            </select>
          </Field>
          <label className="check">
            <input type="checkbox" checked={form.reserve_release} onChange={set("reserve_release")} />
            Airlines may sell reserve seats at a premium when seats are scarce
          </label>
          <label className="check">
            <input type="checkbox" checked={form.demand_feedback} onChange={set("demand_feedback")} />
            Each airline gets a private report on its own flights after every round
          </label>
          <label className="check">
            <input type="checkbox" checked={form.vouchers} onChange={set("vouchers")} />
            Passengers may accept an overnight flight for compensation
          </label>
          <label className="check">
            <input type="checkbox" checked={form.group_splitting} onChange={set("group_splitting")} />
            Split consenting groups (controller approves)
          </label>
          <div className="row2">
            <Field label="Economy seat cap">
              <input type="number" min="0" placeholder="No cap" value={form.economy_seat_cap} onChange={set("economy_seat_cap")} />
            </Field>
            <Field label="Economy price cap">
              <input type="number" min="0" placeholder="No cap" value={form.economy_price_cap} onChange={set("economy_price_cap")} />
            </Field>
          </div>
        </Section>
      </div>
      <div className="card-foot">
        <button type="submit" className="cta block" disabled={busy}>
          <Icon name="play" size={16} />
          {busy ? "Starting…" : "Cancel flight and start recovery"}
        </button>
      </div>
    </form>
  );
}

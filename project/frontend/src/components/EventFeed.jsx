import { useMemo, useState } from "react";

const TYPE_CLASS = {
  DISRUPTION_NOTICE: "bad",
  REJECT: "warn",
  RELEASE: "warn",
  ESCALATION: "human",
  HUMAN_DECISION: "human",
  AGENT_FAILURE: "bad",
  COMMIT: "good",
};

function summary(e) {
  const p = e.payload || {};
  if (p.flights) return `${p.pnr ?? ""} ${p.flights.join(" → ")}${p.reason ? ` (${p.reason})` : ""}`;
  if (p.flight_id) return `${p.flight_id} ${p.route ?? ""} ${p.seats != null ? `${p.seats} seats @ ${p.transfer_price}` : ""}`;
  if (p.pnr) return `${p.pnr}${p.reason ? `: ${p.reason}` : ""}`;
  if (p.round) return `round ${p.round}: ${p.groups} groups, ${p.flights} flights`;
  return "";
}

export default function EventFeed({ events }) {
  const [filter, setFilter] = useState("");
  const shown = useMemo(
    () => events.filter((e) => !filter || e.type === filter).slice(-400).reverse(),
    [events, filter]
  );
  const types = [...new Set(events.map((e) => e.type))];

  return (
    <div className="feed">
      <div className="feed-head">
        <h2>Negotiation log ({events.length})</h2>
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">all messages</option>
          {types.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
      </div>
      <ol>
        {shown.map((e) => (
          <li key={e.seq} className={TYPE_CLASS[e.type] || ""}>
            <span className="seq">#{e.seq}</span>
            <span className="type">{e.type}</span>
            <span className="sender">{e.sender}</span>
            <span className="body">{summary(e)}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

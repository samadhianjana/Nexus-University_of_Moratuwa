import { useMemo, useState } from "react";

const TYPE_CLASS = {
  DISRUPTION_NOTICE: "bad",
  REJECT: "warn",
  RELEASE: "warn",
  ESCALATION: "human",
  HUMAN_DECISION: "human",
  AGENT_FAILURE: "bad",
  COMMIT: "good",
  TIMEOUT: "warn",
  RETRY: "warn",
  AGENT_RECOVERED: "good",
  SEAT_LOSS: "bad",
  PLAN_MODIFIED: "human",
};

function summary(e) {
  const p = e.payload || {};
  if (p.agent) return `${p.agent} round ${p.round ?? "?"}${p.attempt ? ` attempt ${p.attempt}` : ""}${p.reason ? ` (${p.reason})` : ""}`;
  if (p.seats_lost != null) return `${p.flight_id} lost ${p.seats_lost} seats, ${p.affected_pnrs} groups replanned`;
  if (p.from && p.to) return `${p.pnr}: ${p.from.join(" → ")} changed to ${p.to.join(" → ")} by ${p.by}`;
  if (Array.isArray(p.flights)) return `${p.pnr ?? ""} ${p.flights.join(" → ")}${p.reason ? ` (${p.reason})` : ""}`;
  if (p.flight_id) return `${p.flight_id} ${p.route ?? ""} ${p.seats != null ? `${p.seats} seats @ ${p.transfer_price}` : ""}`;
  if (p.pnr) return `${p.pnr}${p.reason ? `: ${p.reason}` : ""}`;
  if (p.round) return `round ${p.round}: ${p.groups} groups, ${p.flights} flights`;
  return "";
}

export default function EventFeed({ events }) {
  const [filter, setFilter] = useState("");
  const [pnr, setPnr] = useState("");
  const shown = useMemo(() => {
    const q = pnr.trim().toLowerCase();
    return events
      .filter((e) => !filter || e.type === filter)
      .filter((e) => !q || String(e.payload?.pnr ?? "").toLowerCase().includes(q) || e.sender.toLowerCase().includes(q))
      .slice(-400)
      .reverse();
  }, [events, filter, pnr]);
  const types = [...new Set(events.map((e) => e.type))];

  return (
    <div className="feed">
      <div className="feed-head">
        <h2>Negotiation log ({events.length})</h2>
        <input
          type="search"
          placeholder="passenger group or agent"
          value={pnr}
          onChange={(e) => setPnr(e.target.value)}
          aria-label="filter by passenger group or agent"
        />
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

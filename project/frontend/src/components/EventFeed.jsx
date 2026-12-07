import { useMemo, useState } from "react";
import Icon from "./Icon.jsx";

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
  FLIGHT_DELAYED: "bad",
  PLAN_MODIFIED: "human",
  AIRLINE_OFFER: "info",
  CALL_FOR_CAPACITY: "info",
  DEMAND_REPORT: "info",
  OFFER_REJECTED: "bad",
  PASSENGER_REQUEST: "info",
};

function summary(e) {
  const p = e.payload || {};
  if (e.type === "DEMAND_REPORT")
    return `to ${p.carrier}: ${p.unmet_seats} seats still wanted on ${p.short_flights} flights, ${p.unwanted_flights} offered flights unused`;
  if (e.type === "OFFER_REJECTED") return `${p.carrier} ${p.flight_id}: ${p.reason}`;
  if (e.type === "FLIGHT_DELAYED")
    return `${p.flight_id} ${p.route ?? ""} lands ${p.minutes} min late: ${p.missed_connections} groups miss their connection, ${p.connections_kept} still connect`;
  if (e.type === "PASSENGER_REQUEST")
    return `${p.pnr} via ${p.by === "passenger-chat" ? "chatbot" : "portal"}: ${p.action}${Array.isArray(p.flights) ? ` ${p.flights.join(" → ")}` : ""}${p.fields?.length ? ` (${p.fields.join(", ")})` : ""}`;
  if (e.type === "CALL_FOR_CAPACITY" && p.self_service) return `self-service for ${p.self_service}: ${p.flights} flights`;
  if (p.agent) return `${p.agent} round ${p.round ?? "?"}${p.attempt ? ` attempt ${p.attempt}` : ""}${p.reason ? ` (${p.reason})` : ""}`;
  if (p.seats_lost != null) return `${p.flight_id} lost ${p.seats_lost} seats, ${p.affected_pnrs} groups replanned`;
  if (p.from && p.to) return `${p.pnr}: ${p.from.join(" → ")} changed to ${p.to.join(" → ")} by ${p.by}`;
  if (Array.isArray(p.flights))
    return `${p.pnr ?? ""} ${p.flights.join(" → ")}${p.route ? `, ${p.route}` : ""}${p.reason ? ` (${p.reason})` : ""}`;
  if (e.type === "COMMIT" && p.approved_by) return `${p.pnr} approved by ${p.approved_by}${p.route ? `, ${p.route}` : ""}`;
  if (p.voucher != null) return `${p.pnr} asks ${p.voucher} to accept an overnight flight`;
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
  const types = [...new Set(events.map((e) => e.type))].sort();

  return (
    <section className="card" aria-labelledby="log-title">
      <div className="card-head">
        <div className="title">
          <Icon name="list" />
          <h2 id="log-title">Negotiation log</h2>
          <span className="chip">{events.length.toLocaleString()} messages</span>
        </div>
        <div className="feed-tools">
          <input
            type="search"
            placeholder="Filter by group or agent"
            value={pnr}
            onChange={(e) => setPnr(e.target.value)}
            aria-label="Filter by passenger group or agent"
          />
          <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by message type">
            <option value="">All message types</option>
            {types.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </div>
      </div>
      {shown.length === 0 ? (
        <div className="empty">
          <Icon name="inbox" size={32} />
          <span>{events.length ? "No messages match the filters." : "Protocol messages appear here as the agents negotiate."}</span>
        </div>
      ) : (
        <ol className="log" aria-live="off">
          {shown.map((e) => (
            <li key={e.seq}>
              <span className="seq">#{e.seq}</span>
              <span>
                <span className={`chip ${TYPE_CLASS[e.type] || ""}`}>{e.type}</span>
              </span>
              <span className="sender" title={e.sender}>
                {e.sender}
              </span>
              <span className="body" title={summary(e)}>
                {summary(e)}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

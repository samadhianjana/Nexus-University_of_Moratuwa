// Turns the protocol message log into the recovery replay: the round and protocol step of every message, the
// agents it travels between, and the state of every agent at any point. Pure functions, no React.

// Message colours, readable on the dashboard's white surfaces.
export const KINDS = {
  disruption: { color: "#dc2626", label: "Disruption or failure" },
  call: { color: "#2563eb", label: "Request" },
  offer: { color: "#0284c7", label: "Seat offer" },
  bid: { color: "#475569", label: "Passenger choice" },
  match: { color: "#ca8a04", label: "Match or seat hold" },
  check: { color: "#0d9488", label: "Verifier check" },
  commit: { color: "#16a34a", label: "Booked" },
  reject: { color: "#d97706", label: "Rejected or released" },
  human: { color: "#7c3aed", label: "Controller" },
};

const KIND_OF_TYPE = {
  DISRUPTION_NOTICE: "disruption",
  SEAT_LOSS: "disruption",
  FLIGHT_DELAYED: "disruption",
  AGENT_FAILURE: "disruption",
  CALL_FOR_CAPACITY: "call",
  RETRY: "call",
  AIRLINE_OFFER: "offer",
  AGENT_RECOVERED: "offer",
  PASSENGER_BID: "bid",
  PROVISIONAL_MATCH: "match",
  SEAT_HOLD: "match",
  CONSTRAINT_CHECK: "check",
  COMMIT: "commit",
  RUN_FINISHED: "commit",
  REJECT: "reject",
  RELEASE: "reject",
  TIMEOUT: "reject",
  ESCALATION: "human",
  HUMAN_DECISION: "human",
  PLAN_MODIFIED: "human",
  DEMAND_REPORT: "call",
  OFFER_REJECTED: "reject",
  PASSENGER_REQUEST: "bid",
  WAITLISTED: "reject",
  CAPACITY_ADDED: "offer",
  PARTNER_REFUSAL: "reject",
  RENEGOTIATION: "call",
};

export const kindOf = (e) => KIND_OF_TYPE[e.type] || "call";

// The protocol, step by step, in the words used on screen.
export const STEPS = [
  {
    n: 1,
    title: "Flight cancelled",
    later: "What changed",
    text: "The flight-ops feed reports the cancellation. Every booking on the flight gets its own passenger agent, which will negotiate for that group.",
    laterText: "Things change while the agents negotiate: seats disappear (an aircraft swap, other customers buying), or a booked first flight will land late and break a connection. Groups that lose their booking go back into the next round.",
    self: "Passenger asks",
    selfText: "After recovery, passengers use the airline's portal or chatbot to state their needs, see other flights, switch or take a refund. Every request runs through the same protocol below: fresh offers, the passenger agent's own filter, a hold and the verifier.",
  },
  {
    n: 2,
    title: "Ask airlines",
    text: "The neutral exchange sends one call for capacity to every airline: how many groups need seats, on which candidate flights. From round 2 each airline also gets a private report on its own flights only: where seats ran short and which offered flights nobody took.",
  },
  {
    n: 3,
    title: "Airlines offer",
    text: "Each airline agent decides privately, with its own optimiser, how many seats to reveal and at what price. With a report it adapts flight by flight: more seats, and reserve seats at a premium, only where demand was unmet. The exchange checks every offer against the offer contract.",
  },
  {
    n: 4,
    title: "Passengers choose",
    text: "Each passenger agent ranks the offers against its own group's needs (arrival deadline, accessibility, staying together) and bids for its favourites, or declines them all. It also names unoffered flights it would accept, without revealing why.",
  },
  {
    n: 5,
    title: "Match",
    text: "The exchange chooses the plan that is best for everyone at once: fewest stranded, then least delay and cost. A group that loses a seat race is told why.",
  },
  {
    n: 6,
    title: "Hold and check",
    text: "The matched seats are held for 45 seconds so nobody else can take them, and the verifier checks the itinerary against airport and policy rules.",
  },
  {
    n: 7,
    title: "Book or escalate",
    text: "A plan that passes is booked at once. Expensive plans and group splits wait for a human controller instead.",
    self: "Book or escalate",
    selfText: "A switch that passes is booked, and only then are the old seats given back. An expensive choice waits for the controller while the passenger keeps the booking they have; if the controller refuses, nothing is lost.",
  },
];

// Messages after the run has finished: passengers acting through the airline's portal or chatbot.
export const SELF_SERVICE = "self";
export const roundName = (r) => (r === SELF_SERVICE ? "Self-service" : `Round ${r}`);
// The title and text of a step, which change for later rounds (what changed) and for self-service.
export function stepInfo(step, round) {
  const info = STEPS[step - 1];
  if (round === SELF_SERVICE && info.self) return { title: info.self, text: info.selfText };
  if (step === 1 && round > 1) return { title: info.later, text: info.laterText };
  return { title: info.title, text: info.text };
}

export const OUTCOME_TEXT =
  "Recovery stops when every group is booked, refunded or waiting for the controller, or when no further round can help.";

// Steps 5 to 7 run group by group, so on screen they are one stage.
export const stageOf = (step) => (step >= 5 && step <= 7 ? 5 : step);

export function stepOf(e) {
  switch (e.type) {
    case "RUN_STARTED":
      return 0;
    case "DISRUPTION_NOTICE":
    case "SEAT_LOSS":
    case "FLIGHT_DELAYED":
    case "PASSENGER_REQUEST":
    case "CAPACITY_ADDED":
      return 1;
    case "AGENT_FAILURE":
      return e.sender === "simulator" ? 1 : 3;
    case "CALL_FOR_CAPACITY":
    case "DEMAND_REPORT":
    case "RENEGOTIATION":
      return 2;
    case "OFFER_REJECTED":
    case "PARTNER_REFUSAL":
    case "AIRLINE_OFFER":
    case "TIMEOUT":
    case "RETRY":
    case "AGENT_RECOVERED":
      return 3;
    case "PASSENGER_BID":
      return 4;
    case "REJECT":
      if (e.payload?.reason === "passenger chose refund") return 7;
      return e.sender.startsWith("passenger") ? 4 : 5;
    case "PROVISIONAL_MATCH":
      return 5;
    case "SEAT_HOLD":
    case "CONSTRAINT_CHECK":
      return 6;
    case "RELEASE":
      return String(e.payload?.reason ?? "").includes("constraint") ? 6 : 7;
    case "RUN_FINISHED":
      return 8;
    default:
      return 7; // COMMIT, ESCALATION, HUMAN_DECISION, PLAN_MODIFIED
  }
}

// The round each message belongs to. Changes reported after a round's bookings (a seat loss) open the next round.
// Everything after RUN_FINISHED is self-service through the portal, not another round.
export function roundsOf(events) {
  const out = new Array(events.length);
  let r = 0;
  let after = false;
  events.forEach((e, i) => {
    if (after) return void (out[i] = SELF_SERVICE);
    if (e.type === "CALL_FOR_CAPACITY") r = e.payload?.round ?? r + 1;
    out[i] = Math.max(1, r);
    if (e.type === "RUN_FINISHED") after = true;
  });
  let next = null;
  for (let i = events.length - 1; i >= 0; i--) {
    if (out[i] === SELF_SERVICE) continue;
    if (events[i].type === "CALL_FOR_CAPACITY") next = out[i];
    else if (stepOf(events[i]) === 1 && next != null) out[i] = next;
  }
  return out;
}

export const carrierOf = (flightId) => String(flightId).slice(0, 2);
// Flight ids in a payload. CAPACITY_ADDED lists whole flights ({flight_id, carrier, ...}), the rest list ids.
const flightsOf = (p) =>
  Array.isArray(p.flights) ? p.flights.map((f) => (typeof f === "string" ? f : f?.flight_id)).filter(Boolean) : [];
const byPassenger = (p) => String(p.by ?? "").startsWith("passenger");
const channel = (p) => (p.by === "passenger-chat" ? "the chatbot" : "the airline's portal");
const airlinesIn = (flights) => [...new Set(flights.map((f) => `airline:${carrierOf(f)}`))];

// How long each message takes in the replay, in beats. Seat-race rejections are most of a run's messages but the
// least interesting, so they pass quickly.
export function beatsOf(e) {
  if (e.type === "REJECT" && !e.sender.startsWith("passenger")) return 0.3;
  if (e.type === "PASSENGER_BID") return 0.6;
  if (e.type === "DISRUPTION_NOTICE" || e.type === "RUN_FINISHED") return 3;
  if (e.type === "CALL_FOR_CAPACITY" || e.type === "ESCALATION" || e.type === "SEAT_LOSS") return 2;
  return 1;
}

// The arrows a message travels along, between agent columns: ops (flight-ops feed), pax (passenger agents), hub
// (the exchange), airline:XX, verifier, human. "airlines" means every airline.
export function legsOf(e) {
  const p = e.payload || {};
  const step = stepOf(e);
  const k = kindOf(e);
  const leg = (from, to, extra = {}) => ({ step, from, to, kind: k, ...extra });
  switch (e.type) {
    case "DISRUPTION_NOTICE":
    case "SEAT_LOSS":
    case "FLIGHT_DELAYED":
    case "CAPACITY_ADDED":
      return [leg("ops", "hub")];
    case "PASSENGER_REQUEST":
      return [leg("pax", "hub")];
    case "AGENT_FAILURE":
      return e.sender === "simulator" ? [leg("ops", "hub")] : [leg(p.agent, "hub")];
    case "CALL_FOR_CAPACITY":
    case "RENEGOTIATION":
      return [leg("hub", "airlines")];
    case "DEMAND_REPORT":
    case "OFFER_REJECTED":
      return [leg("hub", `airline:${p.carrier}`)];
    case "RETRY":
      return [leg("hub", p.agent)];
    case "TIMEOUT":
    case "AGENT_RECOVERED":
      return [leg(p.agent, "hub")];
    case "AIRLINE_OFFER":
    case "PARTNER_REFUSAL":
      return [leg(e.sender, "hub")];
    case "PASSENGER_BID":
      return [leg("pax", "hub")];
    case "REJECT":
      return e.sender.startsWith("passenger") ? [leg("pax", "hub")] : [leg("hub", "pax", { fast: true })];
    case "PROVISIONAL_MATCH":
    case "RELEASE":
      return [leg("hub", "pax")];
    case "SEAT_HOLD":
      return airlinesIn(flightsOf(p)).map((a) => leg("hub", a));
    case "CONSTRAINT_CHECK":
      return [leg("hub", "verifier"), leg("verifier", "hub", { delay: 0.6, kind: p.ok ? "check" : "reject" })];
    case "COMMIT":
      return [...airlinesIn(flightsOf(p)).map((a) => leg("hub", a)), leg("hub", "pax")];
    case "WAITLISTED":
      return [leg("hub", "pax")];
    case "ESCALATION":
      return [leg("hub", "human")];
    case "PLAN_MODIFIED": // a passenger's own switch is booked by the exchange; a controller's change comes from them
      return byPassenger(p) ? [leg("hub", "pax")] : [leg("human", "hub")];
    case "HUMAN_DECISION":
      return [leg("human", "hub")];
    default:
      return [];
  }
}

// The arrows every round shows, even before their first message, so the shape of the protocol is visible.
export function skeleton(airlines) {
  const a = airlines.map((c) => `airline:${c}`);
  return {
    1: [["ops", "hub"]],
    2: a.map((x) => ["hub", x]),
    3: a.map((x) => [x, "hub"]),
    4: [["pax", "hub"]],
    5: [["hub", "pax"]],
    6: [
      ["hub", "verifier"],
      ["verifier", "hub"],
    ],
    7: [
      ["hub", "pax"],
      ["hub", "human"],
    ],
  };
}

// Every airline, passenger group and group size in the log, so the layout stays put while it plays.
export function cast(events) {
  const airlines = new Set();
  const pnrs = new Map(); // pnr -> group size, or null while unknown
  let started = null;
  for (const e of events) {
    const p = e.payload || {};
    if (e.sender.startsWith("airline:")) airlines.add(e.sender.slice(8));
    if (typeof p.agent === "string" && p.agent.startsWith("airline:")) airlines.add(p.agent.slice(8));
    for (const f of flightsOf(p)) airlines.add(carrierOf(f));
    if (p.pnr) pnrs.set(p.pnr, p.size ?? p.context?.size ?? pnrs.get(p.pnr) ?? null);
    if (e.type === "RUN_STARTED") started = p;
  }
  const num = (p) => Number(/(\d+)/.exec(p)?.[1] ?? 0);
  const sorted = new Map([...pnrs.entries()].sort((a, b) => num(a[0]) - num(b[0]) || a[0].localeCompare(b[0])));
  return { airlines: [...airlines].sort(), pnrs: sorted, started };
}

const PAX_DONE = new Set(["committed", "escalated", "refund", "waitlisted"]);

// The state of every agent after the first `upto` messages.
export function stateAt(events, upto) {
  const s = {
    disruption: null,
    finished: null,
    pax: new Map(), // pnr -> { status, size, flights, delay }
    airlines: new Map(), // code -> { offers, seatsOffered, seatsBooked, failed, flights: Map }
    seatLoss: [],
    cancelled: [], // every DISRUPTION_NOTICE so far (a hub-wide or weather disruption cancels several flights)
    bumped: 0,
  };
  // Seats follow each hold by its id, so a switch, a refund or a booking kept during approval moves the right seats.
  const holds = new Map(); // hold_id -> { pnr, flights, state: "held" | "booked" | "gone" }
  const pax = (pnr) => {
    if (!s.pax.has(pnr)) s.pax.set(pnr, { status: "waiting", size: 1, flights: null, delay: null });
    return s.pax.get(pnr);
  };
  const airline = (code) => {
    if (!s.airlines.has(code)) s.airlines.set(code, { offers: 0, seatsOffered: 0, seatsBooked: 0, failed: false, flights: new Map() });
    return s.airlines.get(code);
  };
  const flight = (fid) => {
    const a = airline(carrierOf(fid));
    if (!a.flights.has(fid)) a.flights.set(fid, { offered: 0, price: null, held: 0, booked: 0 });
    return a.flights.get(fid);
  };
  // A seat loss takes seats from groups already booked, but the log has no message per group: a booked group that
  // shows up in the negotiation again after a seat loss has lost its booking.
  const atRisk = new Set();
  const unbook = (flights, size) => {
    for (const fid of flights || []) {
      flight(fid).booked = Math.max(0, flight(fid).booked - size);
      airline(carrierOf(fid)).seatsBooked = Math.max(0, airline(carrierOf(fid)).seatsBooked - size);
    }
  };
  const unbookIfBumped = (pnr) => {
    const g = s.pax.get(pnr);
    if (!g || g.status !== "committed" || !atRisk.has(pnr)) return;
    atRisk.delete(pnr);
    unbook(g.flights, g.size);
    if (holds.has(g.holdId)) holds.get(g.holdId).state = "gone";
    s.bumped += 1;
    g.status = "bumped";
  };

  for (let i = 0; i < Math.min(upto, events.length); i++) {
    const e = events[i];
    const p = e.payload || {};
    if (p.pnr && e.type !== "COMMIT" && e.type !== "HUMAN_DECISION") unbookIfBumped(p.pnr);
    switch (e.type) {
      case "DISRUPTION_NOTICE":
        s.disruption = p;
        s.cancelled.push(p);
        break;
      case "CALL_FOR_CAPACITY":
        if (p.self_service) break; // one passenger looking at options in the portal: nobody else is affected
        for (const g of s.pax.values()) if (!PAX_DONE.has(g.status) && g.status !== "bumped") g.status = "waiting";
        break;
      case "AIRLINE_OFFER": {
        const a = airline(p.carrier ?? e.sender.slice(8));
        a.offers += 1;
        a.seatsOffered += p.seats ?? 0;
        const f = flight(p.flight_id);
        f.offered = p.seats ?? 0;
        f.price = p.transfer_price;
        break;
      }
      case "PASSENGER_BID": {
        const g = pax(p.pnr);
        g.size = p.size ?? g.size;
        if (!p.self_service) g.status = "bid"; // options shown in the portal change nothing until the passenger picks one
        break;
      }
      case "REJECT":
        if (p.reason === "passenger chose refund") pax(p.pnr).status = "refund";
        else if (e.sender.startsWith("passenger")) pax(p.pnr).status = p.reason === "prefers refund" ? "refund" : "no_offer";
        break;
      case "PROVISIONAL_MATCH": {
        const g = pax(p.pnr);
        g.status = "matched";
        g.flights = flightsOf(p);
        break;
      }
      case "SEAT_HOLD": {
        const g = pax(p.pnr);
        if (g.status !== "committed") g.status = "held"; // a booked passenger keeps their booking meanwhile
        if (p.hold_id) holds.set(p.hold_id, { pnr: p.pnr, flights: flightsOf(p), state: "held" });
        for (const fid of flightsOf(p)) flight(fid).held += g.size;
        break;
      }
      case "COMMIT": {
        const g = pax(p.pnr);
        const h = holds.get(p.hold_id);
        const fl = flightsOf(p).length ? flightsOf(p) : h?.flights.length ? h.flights : g.flights || [];
        if (h ? h.state === "held" : g.status !== "committed") {
          for (const fid of fl) {
            const f = flight(fid);
            f.booked += g.size;
            f.held = Math.max(0, f.held - g.size);
            airline(carrierOf(fid)).seatsBooked += g.size;
          }
        }
        if (h) h.state = "booked";
        g.status = "committed";
        g.flights = fl;
        g.booked = fl;
        g.holdId = p.hold_id ?? g.holdId;
        g.delay = p.delay ?? g.delay;
        break;
      }
      case "RELEASE": {
        const g = pax(p.pnr);
        const h = holds.get(p.hold_id);
        const wasBooked = h?.state === "booked";
        if (wasBooked) unbook(h.flights, g.size); // a booking given back: switched, refunded or replaced
        else for (const fid of h ? h.flights : g.flights || []) flight(fid).held = Math.max(0, flight(fid).held - g.size);
        if (h) h.state = "gone";
        if (String(p.reason ?? "").includes("current booking kept")) {
          g.status = "committed"; // the controller refused the passenger's new choice; the old booking stands
          g.flights = g.booked ?? g.flights;
        } else if (g.status !== "committed" || (wasBooked && g.holdId === p.hold_id)) {
          g.status = "released";
        }
        break;
      }
      case "ESCALATION": {
        const g = pax(p.pnr);
        g.status = "escalated";
        g.size = p.context?.size ?? g.size;
        g.flights = p.options?.[0]?.flight_ids ?? g.flights;
        break;
      }
      case "HUMAN_DECISION":
        if (p.status === "rejected" && p.pnr && pax(p.pnr).status !== "committed") pax(p.pnr).status = "released";
        break;
      case "WAITLISTED": {
        const g = pax(p.pnr);
        g.size = p.size ?? g.size;
        g.status = "waitlisted";
        g.flights = null;
        break;
      }
      case "AGENT_FAILURE":
        if (typeof p.agent === "string" && p.agent.startsWith("airline:")) airline(p.agent.slice(8)).failed = true;
        break;
      case "AGENT_RECOVERED":
        if (typeof p.agent === "string" && p.agent.startsWith("airline:")) airline(p.agent.slice(8)).failed = false;
        break;
      case "SEAT_LOSS":
        s.seatLoss.push(p);
        for (const [pnr, g] of s.pax) if (g.status === "committed") atRisk.add(pnr);
        break;
      case "FLIGHT_DELAYED": // a booked group that negotiates again afterwards has missed its connection
        for (const [pnr, g] of s.pax) if (g.status === "committed" && (g.flights || []).includes(p.flight_id)) atRisk.add(pnr);
        break;
      case "RUN_FINISHED":
        s.finished = p;
        atRisk.clear(); // recovery is over: later messages about a group are self-service, not a lost booking
        for (const g of s.pax.values()) if (!PAX_DONE.has(g.status)) g.status = "stranded";
        break;
      default:
        break;
    }
  }
  return s;
}

// Where each passenger group stands, as seat colours in the cabin.
export const PAX_STATUS = {
  waiting: { color: "#cbd5e1", label: "Waiting" },
  bid: { color: "#93c5fd", label: "Bid placed" },
  no_offer: { color: "#fbbf24", label: "Nothing suitable yet" },
  matched: { color: "#fde047", label: "Matched" },
  held: { color: "#facc15", label: "Seats held" },
  committed: { color: "#16a34a", label: "Rebooked" },
  escalated: { color: "#8b5cf6", label: "With controller" },
  refund: { color: "#94a3b8", label: "Refund" },
  released: { color: "#fb923c", label: "Hold released" },
  bumped: { color: "#f97316", label: "Lost booking" },
  stranded: { color: "#dc2626", label: "Stranded" },
  waitlisted: { color: "#0891b2", label: "Waitlisted" },
};

const route = (fl) => (fl && fl.length ? fl.join(" → ") : "");
const stops = (fl) => (!fl || !fl.length ? "" : fl.length === 1 ? " (direct)" : ` (${fl.length - 1} stop${fl.length > 2 ? "s" : ""}, change of plane)`);
// the exchange labels each match and booking itself ("direct" or "1 stop via DEN"); older traces lack the label
const routeNote = (p) => (p.route ? ` (${p.route})` : stops(flightsOf(p)));
const money = (v) => (v == null ? "" : `$${Math.round(v).toLocaleString()}`);
export const mins = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`);
export const clock = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const alsoWanted = (p) => (p.also_wanted?.length ? `; would also take ${p.also_wanted.map(route).join(", ")} if seats were offered` : "");
const agentName = (a) => (typeof a === "string" ? a.replace("airline:", "Airline ") : "an agent");

// One plain-English sentence per message.
export function narrate(e) {
  const p = e.payload || {};
  switch (e.type) {
    case "RUN_STARTED":
      return `Run started: ${p.passengers_total ?? p.passengers} passengers in ${p.groups} groups.`;
    case "DISRUPTION_NOTICE":
      return `${p.flight_id} ${String(p.route ?? "").replace("-", " → ")} is cancelled${p.cause ? ` (${p.cause})` : ""}. The exchange starts recovery.`;
    case "CALL_FOR_CAPACITY":
      if (p.self_service) return `For ${p.self_service}, the exchange asks the airlines for fresh seats on ${p.flights} flights.`;
      return `Round ${p.round}: the exchange asks every airline for seats for ${p.groups} groups on ${p.flights} candidate flights.`;
    case "AIRLINE_OFFER":
      return `Airline ${p.carrier} offers ${p.seats} seats on ${p.flight_id} at ${money(p.transfer_price)} a seat.`;
    case "PASSENGER_BID":
      return `${p.pnr} (${p.size} passengers) bids for ${(p.preferred || []).map(route).join(", ")}${p.voucher != null ? `, if paid a ${money(p.voucher)} voucher` : ""}${alsoWanted(p)}.`;
    case "DEMAND_REPORT": {
      const short = (p.flights || []).filter((f) => f.unmet > 0).sort((a, b) => b.unmet - a.unmet);
      const top = short.slice(0, 3).map((f) => `${f.flight_id} +${f.unmet}`).join(", ");
      return `The exchange tells Airline ${p.carrier}, privately, how its own flights did: ${
        short.length ? `${p.unmet_seats} seats still wanted on ${short.length} flight${short.length > 1 ? "s" : ""} (${top})` : "no demand left unmet"
      }${p.unwanted_flights ? `; ${p.unwanted_flights} offered flight${p.unwanted_flights > 1 ? "s" : ""} nobody took` : ""}.`;
    }
    case "PASSENGER_REQUEST": {
      const how = channel(p);
      if (p.action === "options") return `${p.pnr} asks for other flights through ${how}.`;
      if (p.action === "choose") return `${p.pnr} picks ${route(p.flights)} through ${how}.`;
      if (p.action === "refund") return `${p.pnr} asks for a refund instead of travelling, through ${how}.`;
      if (p.action === "preferences") return `${p.pnr} updates their needs through ${how}${p.fields?.length ? `: ${p.fields.join(", ").replace(/_/g, " ")}` : ""}.`;
      return `${p.pnr} sends a request through ${how}.`;
    }
    case "OFFER_REJECTED":
      return `The exchange refuses Airline ${p.carrier}'s offer on ${p.flight_id}: ${p.reason}.`;
    case "RENEGOTIATION":
      return `Second chance: ${p.groups} group${p.groups === 1 ? "" : "s"} (${p.passengers} passengers) stranded by a refusal are renegotiated, because ${(p.carriers || []).join(", ")} now ${
        (p.carriers || []).length === 1 ? "owes" : "owe"
      } partners seats or changed policy.`;
    case "PARTNER_REFUSAL":
      return `Airline ${p.carrier} keeps ${p.withheld} seat${p.withheld === 1 ? "" : "s"} on ${p.flight_id} for its own passengers (${
        { policy: "it does not take other airlines' passengers", own_first: "own passengers first", below_premium: "partners only at a premium price" }[p.reason] ?? p.reason
      }).`;
    case "REJECT":
      if (p.reason === "passenger chose refund") return `${p.pnr} is refunded; any seats they had go back to the airlines.`;
      return e.sender.startsWith("passenger")
        ? `${p.pnr} declines every offer: ${p.reason}${alsoWanted(p)}.`
        : `${p.pnr} cannot have ${route(flightsOf(p)) || "that plan"}: ${p.reason}.`;
    case "PROVISIONAL_MATCH":
      return `${p.pnr} is matched to ${route(flightsOf(p))}${routeNote(p)} at ${money(p.price)} a seat.`;
    case "SEAT_HOLD":
      return `Seats on ${route(flightsOf(p))} are held for ${p.pnr} for ${p.ttl} s while the plan is checked.`;
    case "CONSTRAINT_CHECK":
      return p.ok
        ? `The verifier checks ${p.pnr}'s itinerary: every rule passes.`
        : `The verifier blocks ${p.pnr}'s itinerary: ${(p.violations || []).map((v) => v.rule).join(", ")}.`;
    case "COMMIT":
      return p.approved_by
        ? `${p.pnr} is rebooked after approval by ${p.approved_by}${p.route ? ` (${p.route})` : ""}.`
        : `${p.pnr} is rebooked on ${route(flightsOf(p))}${routeNote(p)}${p.delay ? `, arriving ${mins(p.delay)} late` : ""}.`;
    case "RELEASE":
      return `The hold for ${p.pnr} is released: ${p.reason}.`;
    case "ESCALATION":
      return `${p.pnr} goes to the operations controller: ${p.reason}.`;
    case "HUMAN_DECISION":
      return `The controller ${p.status} the plan for ${p.pnr}.`;
    case "PLAN_MODIFIED":
      if (byPassenger(p)) return `${p.pnr} switches from ${route(p.from) || "no booking"} to ${route(p.to)}.`;
      return `The controller changed ${p.pnr} from ${route(p.from)} to ${route(p.to)}.`;
    case "FLIGHT_DELAYED":
      return `${p.flight_id} ${String(p.route ?? "").replace("-", " → ")} will land ${mins(p.minutes)} late: ${p.missed_connections} group${p.missed_connections === 1 ? "" : "s"} miss their connection and go back into negotiation; ${p.connections_kept} still make it.`;
    case "SEAT_LOSS":
      return `${p.flight_id} loses ${p.seats_lost} seats mid-negotiation; ${p.affected_pnrs} groups lose their plan.`;
    case "TIMEOUT":
      return `${agentName(p.agent)} did not answer in round ${p.round} (attempt ${p.attempt}).`;
    case "RETRY":
      return `The exchange asks ${agentName(p.agent)} again (attempt ${p.attempt}).`;
    case "AGENT_FAILURE":
      return `${agentName(p.agent)} is marked as failed: ${p.reason}.`;
    case "AGENT_RECOVERED":
      return `${agentName(p.agent)} is answering again.`;
    case "CAPACITY_ADDED":
      return `The weather has cleared: airlines add ${(p.flights || []).length} recovery flights (${(p.flights || []).map((f) => f.flight_id).join(", ")}); only the ${p.waitlisted_pnrs} waitlisted groups are replanned.`;
    case "WAITLISTED":
      return `${p.pnr} (${p.size} passengers) has no seat yet and is waitlisted for new capacity; a refund is still offered.`;
    case "RUN_FINISHED":
      return `Recovery finished: ${p.recovered_pct}% of passengers recovered, ${p.passengers_stranded} stranded${p.passengers_waitlisted ? `, ${p.passengers_waitlisted} waitlisted` : ""}.`;
    default:
      return e.type;
  }
}

// The text on each arrow: what has travelled along it so far this round.
export function arrowLabel(step, from, to, t) {
  if (!t || !t.n) return "";
  const c = (type) => t.types[type] || 0;
  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  if (step === 1 && c("PASSENGER_REQUEST") && t.notes.length > 3) return plural(c("PASSENGER_REQUEST"), "passenger request");
  if (step === 1) return t.notes.join(" · ");
  if (step === 2 && c("DEMAND_REPORT")) return t.notes.filter((n) => n.startsWith("report")).join(" · ");
  if (step === 2 && c("CALL_FOR_CAPACITY") > 1 && t.notes[0]?.startsWith("fresh")) return `fresh seats for ${c("CALL_FOR_CAPACITY")} passenger requests`;
  if (step === 2) return t.notes[0] ?? "seats needed";
  if (step === 3 && to === "hub") {
    const parts = [];
    if (c("AIRLINE_OFFER")) parts.push(`${plural(c("AIRLINE_OFFER"), "offer")} · ${t.seats} seats`);
    if (c("PARTNER_REFUSAL")) parts.push(`${plural(c("PARTNER_REFUSAL"), "flight")} kept from partners`);
    if (c("TIMEOUT")) parts.push(plural(c("TIMEOUT"), "timeout"));
    if (c("AGENT_FAILURE")) parts.push("failed");
    if (c("AGENT_RECOVERED")) parts.push("back");
    return parts.join(" · ");
  }
  if (step === 3) return [c("RETRY") && plural(c("RETRY"), "retry", "retries"), c("OFFER_REJECTED") && `${c("OFFER_REJECTED")} offers refused`].filter(Boolean).join(" · ");
  if (step === 4) return [c("PASSENGER_BID") && plural(c("PASSENGER_BID"), "bid"), c("REJECT") && `${c("REJECT")} declined`].filter(Boolean).join(" · ");
  if (step === 5) return [c("PROVISIONAL_MATCH") && `${c("PROVISIONAL_MATCH")} matched`, c("REJECT") && `${c("REJECT")} lost a seat race`].filter(Boolean).join(" · ");
  if (step === 6 && to === "verifier") return `${plural(t.n, "itinerary", "itineraries")} to check`;
  if (step === 6 && from === "verifier") return `${t.ok} pass · ${t.bad} blocked`;
  if (step === 6 && to === "pax") return `${plural(t.n, "hold")} released`;
  if (step === 6) return plural(t.n, "seat hold");
  if (step === 7 && to === "pax")
    return [
      c("COMMIT") && `${plural(c("COMMIT"), "group")} booked`,
      c("PLAN_MODIFIED") && plural(c("PLAN_MODIFIED"), "switch", "switches"),
      c("REJECT") && plural(c("REJECT"), "refund"),
      c("RELEASE") && `${c("RELEASE")} released`,
    ]
      .filter(Boolean)
      .join(" · ");
  if (step === 7 && to === "human") return `${t.n} need approval`;
  if (step === 7 && from === "human") return plural(t.n, "decision");
  if (step === 7) return plural(t.n, "booking");
  return String(t.n);
}

export function noteOf(e) {
  const p = e.payload || {};
  if (e.type === "DISRUPTION_NOTICE") return `${p.flight_id} cancelled`;
  if (e.type === "SEAT_LOSS") return `${p.flight_id} −${p.seats_lost} seats`;
  if (e.type === "FLIGHT_DELAYED") return `${p.flight_id} +${p.minutes} min: ${p.missed_connections} missed`;
  if (e.type === "CAPACITY_ADDED") return `+${(p.flights || []).length} recovery flights`;
  if (e.type === "AGENT_FAILURE") return "exchange outage";
  if (e.type === "CALL_FOR_CAPACITY") return p.self_service ? `fresh seats for ${p.self_service}?` : `seats for ${p.groups} groups?`;
  if (e.type === "PASSENGER_REQUEST")
    return `${p.pnr}: ${{ options: "other flights?", choose: "switch", refund: "refund", preferences: "new needs" }[p.action] ?? p.action}`;
  if (e.type === "DEMAND_REPORT") return p.short_flights ? `report: ${p.unmet_seats} seats short on ${p.short_flights} flights` : "report: nothing short";
  return null;
}

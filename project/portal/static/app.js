// Nexus Air portal: booking widget, trip panel, chatbot and demo controls.
// Every action goes to the portal service (/portal-api), which calls the FlightRescue exchange.

const $ = (sel, root = document) => root.querySelector(sel);
const state = { sid: null, mode: "guided", booking: null, tts: false, polling: null };

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c.nodeType ? c : String(c));
  return node;
}

async function api(path, options = {}) {
  const res = await fetch(`/portal-api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (!res.ok) throw new Error((data && data.detail) || `Request failed (${res.status})`);
  return data;
}

function toast(text, ms = 4200) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}

// ------------------------------------------------------------------ tabs and dates

function showTab(name) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.dataset.panel === name));
}
document.querySelectorAll("[data-tab]").forEach(a => a.addEventListener("click", () => showTab(a.dataset.tab)));
const today = new Date();
const fmtDate = d => d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
$("#dep-date").value = fmtDate(today);
$("#status-date").value = fmtDate(today);

// ------------------------------------------------------------------ trip panel

const STATUS_LABEL = {
  rebooked: "Confirmed",
  pending_approval: "Awaiting approval",
  refund: "Refund requested",
  stranded: "Action needed",
  waitlisted: "On the waitlist",
  waiting: "In progress",
};

function legRow(leg, cancelled = false) {
  return el("div", { class: `leg${cancelled ? " cancelled" : ""}`, title: `Exchange reference ${leg.ref}` },
    el("div", {}, el("div", { class: "time" }, leg.departs), el("div", { class: "place" }, `${leg.from_city} (${leg.from})`)),
    el("div", { class: "mid" },
      el("div", {}, el("span", { class: "airline" }, `${leg.flight} · ${leg.airline}`), leg.partner ? el("span", { class: "partner-tag" }, "Partner") : null),
      el("div", { class: "line" }),
      el("div", {}, cancelled ? "Cancelled" : "Nonstop")),
    el("div", { style: "text-align:right" }, el("div", { class: "time" }, leg.arrives), el("div", { class: "place" }, `${leg.to_city} (${leg.to})`)));
}

function itinBlock(title, it, passengers) {
  return el("div", { class: "itin" },
    el("div", { class: "itin-title" }, el("span", {}, title),
      el("span", {}, `${passengers} passenger${passengers > 1 ? "s" : ""} · ${it.route_text} · arrives ${it.arrives}`)),
    it.legs.map(l => legRow(l)));
}

function needsChips(prefs) {
  const chips = [];
  if (prefs.arrive_by) chips.push(`Arrive by ${prefs.arrive_by}`);
  if (prefs.wheelchair_assistance) chips.push("Wheelchair assistance");
  if (prefs.keep_group_together) chips.push("Keep group together");
  if (!prefs.overnight_ok) chips.push("No overnight arrival");
  if (prefs.direct_only) chips.push("Direct flights only");
  return chips;
}

function renderTrip(b) {
  state.booking = b;
  const trip = $("#trip");
  trip.replaceChildren();
  trip.classList.remove("hidden");
  const o = b.original;
  trip.append(
    el("div", { class: "alert alert-bad" }, el("span", { class: "alert-ico" }, "!"),
      el("div", {}, el("strong", {}, `Flight ${o.flight} ${o.from_city} → ${o.to_city} at ${o.departs} was cancelled.`),
        el("div", {}, "We're sorry for the disruption. Rebooking is free, including on our partner airlines."))),
    el("div", { class: "trip-head" },
      el("div", {}, el("h2", {}, `${b.from_city} to ${b.to_city}`),
        el("div", { class: "muted" }, `Booking ${b.pnr} · ${b.passengers} passenger${b.passengers > 1 ? "s" : ""} · originally arriving ${b.scheduled_arrival}`)),
      el("span", { class: `status-chip st-${b.status}` }, STATUS_LABEL[b.status] || b.status)),
    el("p", {}, b.status_text + "." + (b.delay_minutes ? ` New arrival is ${Math.floor(b.delay_minutes / 60)}h ${b.delay_minutes % 60}m later than planned.` : "")),
  );
  if (b.split && b.split.length) b.split.forEach((p, i) => trip.append(itinBlock(`Part ${i + 1} of your group`, p.itinerary, p.passengers)));
  else if (b.itinerary) trip.append(itinBlock(b.status === "pending_approval" ? "Seats held for you" : "Your new itinerary", b.itinerary, b.passengers));
  const chips = needsChips(b.preferences);
  if (chips.length) trip.append(el("div", {}, el("strong", {}, "Your needs"), el("div", { class: "needs" }, chips.map(c => el("span", { class: "need" }, c)))));
  trip.append(
    el("div", { class: "actions" },
      el("button", { class: "btn btn-primary", onclick: loadOptions }, "See other flights"),
      b.status !== "refund" ? el("button", { class: "btn btn-ghost", onclick: requestRefund }, "Request a refund") : null,
      el("button", { class: "btn", onclick: () => openChat("Hi, I'd like help with my booking.") }, "Chat with us")),
    el("div", { class: "options", id: "trip-options" }));
}

async function retrieve(ref) {
  try {
    const r = await api(`/session/${state.sid}/login`, { method: "POST", body: { booking_ref: ref } });
    renderTrip(r.booking);
    $("#trip").scrollIntoView({ behavior: "smooth", block: "start" });
    chatPush("bot", `I can see booking ${r.booking.pnr}. Ask me anything about your new trip.`);
  } catch (e) { toast(e.message); }
}
$("#manage-form").addEventListener("submit", e => { e.preventDefault(); retrieve($("#booking-ref").value.trim()); });

async function loadOptions() {
  const box = $("#trip-options");
  box.replaceChildren(el("div", { class: "muted" }, "Asking our partner airlines for seats…"));
  try {
    const r = await api(`/session/${state.sid}/options`);
    const opts = (r.cards.find(c => c.type === "options") || { options: [] }).options;
    box.replaceChildren();
    if (!opts.length) { box.append(el("div", { class: "muted" }, "No other flight fits your needs right now. Your current plan is the best available.")); return; }
    opts.forEach(o => box.append(optionRow(o, () => selectOption(o.option_id))));
  } catch (e) { box.replaceChildren(el("div", { class: "muted" }, e.message)); }
}

function optionRow(o, onSelect) {
  return el("div", { class: "option", title: `Exchange references ${o.refs.join(", ")}` },
    el("div", {},
      el("div", { class: "o-main" }, `${o.summary} · arrives ${o.arrives}`, o.needs_check ? el("span", { class: "badge-check" }, "Quick approval") : null),
      el("div", { class: "o-sub" }, o.legs.map(l => `${l.airline}: ${l.from} ${l.departs} → ${l.to} ${l.arrives}`).join("  ·  "),
        `  ·  ${o.route_text}`)),
    el("button", { class: "btn btn-primary btn-small", onclick: onSelect }, "Select"));
}

async function selectOption(optionId) {
  try {
    const r = await api(`/session/${state.sid}/select`, { method: "POST", body: { option_id: optionId } });
    openChat();
    showReply(r);
  } catch (e) { toast(e.message); }
}

async function requestRefund() {
  try {
    const r = await api(`/session/${state.sid}/refund-request`, { method: "POST" });
    openChat();
    showReply(r);
  } catch (e) { toast(e.message); }
}

// ------------------------------------------------------------------ chat

function openChat(prefill) {
  $("#chat").classList.remove("hidden");
  $("#chat-launcher").classList.add("hidden");
  if (!$("#chat-body").children.length) {
    chatPush("bot", state.booking
      ? `Hello! I can see booking ${state.booking.pnr}. How can I help?`
      : "Hello! I'm the Nexus Air assistant. Type your booking reference (for example PNR0007) and I'll look up your trip.");
  }
  if (prefill) $("#chat-text").value = prefill;
  $("#chat-text").focus();
}
function closeChat() { $("#chat").classList.add("hidden"); $("#chat-launcher").classList.remove("hidden"); }

function chatPush(who, text) {
  if (!text) return null;
  const m = el("div", { class: `msg ${who}` }, text);
  $("#chat-body").append(m);
  $("#chat-body").scrollTop = $("#chat-body").scrollHeight;
  if (who === "bot") speak(text);
  return m;
}

function chatCard(card) {
  const body = $("#chat-body");
  let node = null;
  if (card.type === "options") {
    node = el("div", { class: "card" }, el("h4", {}, card.options.length ? "Alternatives for you" : "No alternatives right now"),
      card.options.map(o => el("div", { class: "opt", title: `Exchange references ${o.refs.join(", ")}` },
        el("div", {}, el("strong", {}, o.summary), el("div", { class: "muted" }, `Arrives ${o.arrives} · ${o.route_text}${o.needs_check ? " · quick approval" : ""}`)),
        el("button", { class: "btn btn-primary btn-small", onclick: () => selectOption(o.option_id) }, "Select"))));
  } else if (card.type === "confirm") {
    const what = card.kind === "refund" ? "Cancel your new flight and request a full refund."
      : `Switch to ${card.option.summary}, arriving ${card.option.arrives}.${card.option.needs_check ? " Seats will be held for a quick approval by our operations team." : ""}`;
    settleOpenConfirmCards("Replaced by a newer request");  // only the latest request can be confirmed
    const yes = el("button", { class: "btn btn-primary btn-small" }, "Confirm");
    const no = el("button", { class: "btn btn-small" }, "Not now");
    const row = el("div", { class: "row" }, yes, no);
    yes.addEventListener("click", async () => {
      yes.disabled = no.disabled = true;
      yes.textContent = "Confirming…";
      const ok = await sendAction(`/session/${state.sid}/confirm`);
      settleCard(row, ok ? "✓ Confirmed" : "Not completed");
    });
    no.addEventListener("click", async () => {
      yes.disabled = no.disabled = true;
      await sendAction(`/session/${state.sid}/cancel`);
      settleCard(row, "Cancelled");
    });
    node = el("div", { class: "card confirm-card" }, el("h4", {}, "Please confirm"), el("div", {}, what), row);
  } else if (card.type === "booking") {
    const b = card.booking;
    const it = b.itinerary;
    node = el("div", { class: "card" }, el("h4", {}, `Booking ${b.pnr} · ${STATUS_LABEL[b.status] || b.status}`),
      el("div", {}, it ? `${it.summary}, ${b.from} → ${b.to}, arrives ${it.arrives}` : b.status_text));
  } else if (card.type === "quick_replies") {
    node = el("div", { class: "chips" }, card.items.map(q => el("button", { class: "chip", onclick: () => send(q) }, q)));
  }
  if (node) { body.append(node); body.scrollTop = body.scrollHeight; }
}

function showReply(r) {
  if (r.reply) chatPush("bot", r.reply);
  (r.cards || []).forEach(chatCard);
  if (r.booking) renderTrip(r.booking);
  setMode(r.mode);
}

// A confirm card that has been answered shows the outcome instead of its buttons.
function settleCard(row, text) {
  row.replaceChildren(el("span", { class: "settled" }, text));
}
function settleOpenConfirmCards(text) {
  document.querySelectorAll(".confirm-card .row").forEach(r => { if (r.querySelector("button")) settleCard(r, text); });
}

async function sendAction(path) {
  try { showReply(await api(path, { method: "POST" })); return true; }
  catch (e) { chatPush("bot", `Sorry, that didn't work: ${e.message}`); return false; }
}

async function send(text) {
  if (!text) return;
  settleOpenConfirmCards("Answered in chat");  // a typed reply (e.g. "yes") answers the open card
  chatPush("user", text);
  const typing = chatPush("bot", "Typing…");
  typing.classList.add("typing");
  try {
    const r = await api(`/session/${state.sid}/chat`, { method: "POST", body: { message: text } });
    typing.remove();
    showReply(r);
  } catch (e) {
    typing.remove();
    chatPush("bot", `Sorry, something went wrong: ${e.message}`);
  }
}
$("#chat-form").addEventListener("submit", e => {
  e.preventDefault();
  const t = $("#chat-text").value.trim();
  $("#chat-text").value = "";
  send(t);
});

function setMode(mode) {
  if (!mode) return;
  state.mode = mode;
  $("#chat-mode").textContent = mode === "ai" ? "Online · AI assistant" : "Online · quick mode";
}

// voice: browser speech recognition (Chrome) and speech synthesis
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!Recognition) $("#mic-btn").classList.add("hidden");
let recognizer = null;
$("#mic-btn").addEventListener("click", () => {
  if (recognizer) { recognizer.stop(); return; }
  recognizer = new Recognition();
  recognizer.lang = "en-GB";
  recognizer.interimResults = true;
  const mic = $("#mic-btn");
  mic.classList.add("listening");
  mic.setAttribute("aria-pressed", "true");
  recognizer.onresult = ev => {
    const res = ev.results[ev.results.length - 1];
    $("#chat-text").value = res[0].transcript;
    if (res.isFinal) { $("#chat-text").value = ""; send(res[0].transcript); }
  };
  recognizer.onerror = ev => toast(`Voice input stopped: ${ev.error}`);
  recognizer.onend = () => { mic.classList.remove("listening"); mic.setAttribute("aria-pressed", "false"); recognizer = null; };
  recognizer.start();
});
function toggleTts() {
  state.tts = !state.tts;
  $("#tts-btn").setAttribute("aria-pressed", String(state.tts));
  $("#tts-btn").textContent = state.tts ? "🔊" : "🔈";
  if (!state.tts) window.speechSynthesis && speechSynthesis.cancel();
}
function speak(text) {
  if (!state.tts || !window.speechSynthesis || text === "Typing…") return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-GB";
  speechSynthesis.speak(u);
}

// ------------------------------------------------------------------ demo controls

function openDemo() { $("#demo").classList.remove("hidden"); refreshDemo(); }
function closeDemo() { $("#demo").classList.add("hidden"); clearInterval(state.polling); state.polling = null; }

async function refreshDemo() {
  try {
    const d = await api("/demo");
    const status = $("#demo-status");
    const table = $("#demo-bookings");
    if (!d.run_id) { status.textContent = "No disruption yet. Start one above."; table.replaceChildren(); return; }
    const m = d.metrics || {};
    status.textContent = d.status === "finished"
      ? `Run ${d.run_id}: finished. ${m.passengers_recovered ?? "?"} of ${m.passengers_total ?? "?"} passengers recovered. Click a booking to open it.`
      : `Run ${d.run_id}: ${d.status}…`;
    if (d.status !== "finished") {
      if (!state.polling) state.polling = setInterval(refreshDemo, 1000);
      return;
    }
    clearInterval(state.polling); state.polling = null;
    table.replaceChildren(el("tr", {}, ["Booking", "Passengers", "Status", "Wheelchair", "Arrive by"].map(h => el("th", {}, h))),
      ...d.bookings.map(b => el("tr", { class: "clickable", onclick: () => { closeDemo(); showTab("manage"); $("#booking-ref").value = b.pnr; retrieve(b.pnr); } },
        el("td", {}, b.pnr), el("td", {}, b.passengers), el("td", {}, STATUS_LABEL[b.status] || b.status),
        el("td", {}, b.accessibility ? "Yes" : ""), el("td", {}, b.deadline_time || ""))));
  } catch (e) { $("#demo-status").textContent = e.message; }
}

$("#demo-form").addEventListener("submit", async e => {
  e.preventDefault();
  const f = new FormData(e.target);
  const body = {
    seed: Number(f.get("seed")), passengers: Number(f.get("passengers")), high_load: f.get("high_load") === "on",
    failed_airline: f.get("failed_airline") || null, seat_loss_events: Number(f.get("seat_loss_events")),
    second_disruption: f.get("second_disruption") === "on",
  };
  try {
    const r = await api("/demo/start", { method: "POST", body });
    $("#demo-status").textContent = `Started run ${r.run_id}…`;
    $("#demo-bookings").replaceChildren();
    state.booking = null; $("#trip").classList.add("hidden"); $("#chat-body").replaceChildren();
    refreshDemo();
  } catch (err) { $("#demo-status").textContent = err.message; }
});
$("#use-form").addEventListener("submit", async e => {
  e.preventDefault();
  const id = new FormData(e.target).get("run_id").trim();
  if (!id) return;
  try { await api("/demo/use", { method: "POST", body: { run_id: id } }); refreshDemo(); } catch (err) { $("#demo-status").textContent = err.message; }
});
if (new URLSearchParams(location.search).has("demo")) openDemo();

// ------------------------------------------------------------------ start

(async function init() {
  try {
    const s = await api("/session", { method: "POST" });
    state.sid = s.session_id;
    setMode(s.chat_mode);
    const h = await api("/health");
    $("#health-line").textContent = `Exchange: ${h.exchange} · Chat: ${h.chat_mode === "ai" ? h.model : "quick mode"}${h.run_id ? ` · Run ${h.run_id}` : ""}`;
  } catch (e) { $("#health-line").textContent = `Portal error: ${e.message}`; }
})();

"""The Nexus Air assistant: a passenger-facing chatbot over the FlightRescue exchange.

AI at the edges, rules at the core. The language model only talks and picks tools; every tool calls
the exchange, where the passenger agent filters offers, seats are held atomically, the verifier checks
the plan and costly plans go to the human controller. Booking and refunds need the passenger's
confirmation in a later turn (or a button press), and the model can only pick option ids that the
exchange returned. Without a model key the same actions run in guided mode (keywords and buttons).
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date

from . import brand
from .client import ExchangeError, FlightRescueClient
from .llm import ChatModel, LLMError

MAX_TOOL_STEPS = 6
QUICK_REPLIES = ["Show me other flights", "I need to arrive by 18:00", "Direct flights only, please", "I need wheelchair assistance", "I'd like a refund"]


@dataclass
class Session:
    session_id: str
    run_id: str | None
    pnr: str | None = None
    history: list[dict] = field(default_factory=list)  # model conversation (no system message)
    options: dict[str, dict] = field(default_factory=dict)  # option_id -> passenger view (with exchange refs)
    pending: dict | None = None  # {"kind": "choose"|"refund", "option_id"?, "turn"}
    turn: int = 0


class Reply:
    """What one user turn (or button press) returns to the page."""

    def __init__(self) -> None:
        self.text = ""
        self.cards: list[dict] = []
        self.booking: dict | None = None

    def to_dict(self, mode: str) -> dict:
        return {"reply": self.text, "cards": self.cards, "booking": self.booking, "mode": mode}


def parse_clock(text: str | None) -> int | None:
    """'18:30', '6:30 pm', '7pm', '19' -> minutes from midnight (None if not a time)."""
    if not text:
        return None
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", text.strip().lower())
    if not m:
        return None
    h, mins, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ampm and ampm.startswith("p") and h < 12:
        h += 12
    if ampm and ampm.startswith("a") and h == 12:
        h = 0
    if h > 23 or mins > 59:
        return None
    return h * 60 + mins


def find_booking_ref(text: str) -> str | None:
    m = re.search(r"\bpnr\s*-?\s*(\d{1,4})\b", text, re.IGNORECASE)
    return f"PNR{int(m.group(1)):04d}" if m else None


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "retrieve_booking",
            "description": "Open the passenger's booking by its booking reference (e.g. PNR0007). Needed before anything else.",
            "parameters": {
                "type": "object",
                "properties": {"booking_reference": {"type": "string"}},
                "required": ["booking_reference"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_booking",
            "description": "Current state of the open booking: cancelled flight, new itinerary, status and stated needs.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_preferences",
            "description": "Record the passenger's needs. Only pass fields the passenger actually stated.",
            "parameters": {
                "type": "object",
                "properties": {
                    "arrive_by": {"type": "string", "description": "Latest acceptable arrival today, 24h HH:MM"},
                    "clear_arrive_by": {"type": "boolean", "description": "True if the passenger no longer has a deadline"},
                    "wheelchair_assistance": {"type": "boolean"},
                    "keep_group_together": {"type": "boolean"},
                    "overnight_ok": {"type": "boolean", "description": "Whether arriving after midnight is acceptable"},
                    "direct_only": {"type": "boolean", "description": "True if the passenger wants direct flights only (no change of plane)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_alternative_flights",
            "description": "Ask the airlines for fresh offers and return up to 3 verified alternatives that fit the passenger's needs, each with an option_id.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_option",
            "description": "Prepare to switch to one option_id from find_alternative_flights. Does NOT book: the passenger must then confirm.",
            "parameters": {
                "type": "object",
                "properties": {"option_id": {"type": "string"}},
                "required": ["option_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_refund",
            "description": "Prepare a refund instead of travelling. Does NOT refund: the passenger must then confirm.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "confirm_pending",
            "description": "Carry out the proposed switch or refund. Only after the passenger clearly said yes to it in their latest message.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_pending",
            "description": "Drop the proposed switch or refund (the passenger changed their mind).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


def system_prompt(session: Session) -> str:
    today = date.today().strftime("%A %d %B %Y")
    opened = f"The open booking is {session.pnr}." if session.pnr else "No booking is open yet: ask for the booking reference."
    return f"""You are the Nexus Air virtual assistant on the airline's website. Nexus Air is a fictional airline in a simulation; all bookings are synthetic. Today is {today}. {opened}

You help passengers whose flight was cancelled: explain their new itinerary, record their needs, offer alternatives, switch flights, or arrange a refund.

Rules:
- Use only facts returned by your tools. Never invent flights, times, seats, prices, compensation or policies.
- Rebooking after a cancellation costs the passenger nothing. Do not discuss money amounts or compensation; say the team will follow up if asked.
- To change flights: call find_alternative_flights, present the options briefly, call propose_option for the one the passenger picks, ask them to confirm, and call confirm_pending only after they say yes in a new message.
- The same for refunds: propose_refund, ask, then confirm_pending after a yes.
- If an option "needs_check", tell the passenger the seats will be held while the operations team gives a quick approval.
- Only discuss this passenger's booking. Never reveal other bookings, airline inventory or internal reasoning.
- Times are local, 24-hour clock. Keep replies short and warm: two to four sentences, no markdown headings. The page shows option cards and buttons, so do not repeat every detail."""


class Assistant:
    def __init__(self, client: FlightRescueClient, model: ChatModel | None) -> None:
        self.client = client
        self.model = model

    @property
    def mode(self) -> str:
        return "ai" if self.model is not None else "guided"

    # ------------------------------------------------------------------ actions (tools, guided mode, buttons)

    def _need_booking(self, session: Session) -> None:
        if not session.run_id:
            raise ExchangeError(409, "No disruption is active in this demo. Start one from the demo panel.")
        if not session.pnr:
            raise ExchangeError(400, "No booking is open yet. Ask for the booking reference.")

    def retrieve(self, session: Session, ref: str, out: Reply) -> dict:
        if not session.run_id:
            raise ExchangeError(409, "No disruption is active in this demo. Start one from the demo panel.")
        pnr = find_booking_ref(ref) or ref.strip().upper()
        view = brand.booking_view(self.client.booking(session.run_id, pnr))
        session.pnr, session.options, session.pending = view["pnr"], {}, None
        out.booking = view
        out.cards.append({"type": "booking", "booking": view})
        return view

    def booking(self, session: Session, out: Reply) -> dict:
        self._need_booking(session)
        view = brand.booking_view(self.client.booking(session.run_id, session.pnr))
        out.booking = view
        return view

    def preferences(self, session: Session, out: Reply, **kw) -> dict:
        self._need_booking(session)
        prefs: dict = {}
        if kw.get("clear_arrive_by"):
            prefs["clear_deadline"] = True
        elif kw.get("arrive_by"):
            minutes = parse_clock(kw["arrive_by"])
            if minutes is None:
                raise ExchangeError(400, f"could not read the time '{kw['arrive_by']}'")
            prefs["deadline"] = minutes
        for src, dst in (
            ("wheelchair_assistance", "accessibility"),
            ("keep_group_together", "keep_together"),
            ("overnight_ok", "overnight_ok"),
        ):
            if kw.get(src) is not None:
                prefs[dst] = bool(kw[src])
        if kw.get("direct_only") is not None:
            prefs["max_connections"] = 0 if kw["direct_only"] else 1
        view = brand.booking_view(self.client.set_preferences(session.run_id, session.pnr, prefs))
        out.booking = view
        return view["preferences"]

    def options(self, session: Session, out: Reply) -> list[dict]:
        self._need_booking(session)
        raw = self.client.options(session.run_id, session.pnr, limit=3)
        session.options = {f"opt{i + 1}": brand.option_view(f"opt{i + 1}", o) for i, o in enumerate(raw)}
        views = list(session.options.values())
        out.cards.append({"type": "options", "options": views})
        return views

    def propose(self, session: Session, option_id: str, out: Reply) -> dict:
        self._need_booking(session)
        view = session.options.get(option_id)
        if view is None:
            raise ExchangeError(400, f"unknown option '{option_id}': search for alternatives first")
        session.pending = {"kind": "choose", "option_id": option_id, "turn": session.turn}
        out.cards.append({"type": "confirm", "kind": "choose", "option": view})
        return view

    def propose_refund(self, session: Session, out: Reply) -> None:
        self._need_booking(session)
        session.pending = {"kind": "refund", "turn": session.turn}
        out.cards.append({"type": "confirm", "kind": "refund"})

    def confirm(self, session: Session, out: Reply, actor: str) -> dict:
        self._need_booking(session)
        p = session.pending
        if p is None:
            raise ExchangeError(400, "nothing is waiting for confirmation")
        session.pending = None
        if p["kind"] == "refund":
            result = self.client.refund(session.run_id, session.pnr)
            view = brand.booking_view(result["booking"])
            outcome = "refund"
        else:
            option = session.options[p["option_id"]]
            result = self.client.choose(session.run_id, session.pnr, option["refs"], actor)
            view = brand.booking_view(result["booking"])
            outcome = result["status"]
            session.options = {}
        out.booking = view
        out.cards.append({"type": "booking", "booking": view})
        return {"outcome": outcome, "status_text": view["status_text"], "itinerary": view["itinerary"]}

    def cancel(self, session: Session) -> None:
        session.pending = None

    # ------------------------------------------------------------------ one chat turn

    def chat(self, session: Session, text: str) -> Reply:
        session.turn += 1
        out = Reply()
        if self.model is not None:
            try:
                self._model_turn(session, text, out)
                return out
            except LLMError:
                out = Reply()  # fall back for this turn
                self._guided_turn(session, text, out)
                out.text = "(Our assistant is in quick mode right now.) " + out.text
                return out
        self._guided_turn(session, text, out)
        return out

    def _run_tool(self, session: Session, name: str, args: dict, out: Reply) -> dict:
        try:
            if name == "retrieve_booking":
                return {"booking": self.retrieve(session, str(args.get("booking_reference", "")), out)}
            if name == "get_booking":
                return {"booking": self.booking(session, out)}
            if name == "update_preferences":
                return {"saved_preferences": self.preferences(session, out, **args)}
            if name == "find_alternative_flights":
                views = self.options(session, out)
                return {"options": views} if views else {"options": [], "note": "no alternative fits right now"}
            if name == "propose_option":
                return {"proposed": self.propose(session, str(args.get("option_id", "")), out), "next": "ask the passenger to confirm"}
            if name == "propose_refund":
                self.propose_refund(session, out)
                return {"proposed": "refund", "next": "ask the passenger to confirm"}
            if name == "confirm_pending":
                if session.pending is None:
                    return {"error": "nothing is waiting for confirmation"}
                if session.pending["turn"] >= session.turn:
                    return {"error": "the passenger has not confirmed yet: ask them first, then wait for their answer"}
                return {"done": self.confirm(session, out, actor="passenger-chat")}
            if name == "cancel_pending":
                self.cancel(session)
                return {"cancelled": True}
            return {"error": f"unknown tool {name}"}
        except ExchangeError as exc:
            return {"error": exc.detail}

    def _model_turn(self, session: Session, text: str, out: Reply) -> None:
        session.history.append({"role": "user", "content": text})
        for _ in range(MAX_TOOL_STEPS):
            msg = self.model.complete([{"role": "system", "content": system_prompt(session)}] + session.history, TOOLS)
            calls = msg.get("tool_calls")
            if not calls:
                out.text = (msg.get("content") or "").strip() or "How else can I help with your trip?"
                session.history.append({"role": "assistant", "content": out.text})
                return
            session.history.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for call in calls:
                fn = call.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                result = self._run_tool(session, fn.get("name", ""), args if isinstance(args, dict) else {}, out)
                session.history.append(
                    {"role": "tool", "tool_call_id": call.get("id", uuid.uuid4().hex), "content": json.dumps(result)}
                )
        out.text = "Sorry, that took longer than expected. Could you say that again?"
        session.history.append({"role": "assistant", "content": out.text})

    # ------------------------------------------------------------------ guided mode (no model)

    def _guided_turn(self, session: Session, text: str, out: Reply) -> None:
        t = text.lower().strip()
        try:
            ref = find_booking_ref(text)
            if ref:
                v = self.retrieve(session, ref, out)
                out.text = f"I found booking {v['pnr']}. {self._summary(v)}"
                out.cards.append({"type": "quick_replies", "items": QUICK_REPLIES})
                return
            if not session.pnr:
                out.text = "Hello! Please type your booking reference (for example PNR0007) and I'll look up your trip."
                return
            if session.pending and re.search(r"\b(yes|yeah|yep|confirm|ok|okay|sure|go ahead|please do)\b", t):
                r = self.confirm(session, out, actor="passenger-chat")
                out.text = self._outcome_text(r)
                return
            if session.pending and re.search(r"\b(no|cancel|not now|stop)\b", t):
                self.cancel(session)
                out.text = "No problem, nothing was changed."
                return
            if "refund" in t:
                self.propose_refund(session, out)
                out.text = "I can cancel your new flight and request a full refund instead. Shall I go ahead?"
                return
            pick = re.search(r"\b(?:option\s*(\d)|(first|second|third))\b", t)
            if pick and session.options:
                n = int(pick.group(1)) if pick.group(1) else ["first", "second", "third"].index(pick.group(2)) + 1
                v = self.propose(session, f"opt{n}", out)
                out.text = f"Switch to {v['summary']}, arriving {v['arrives']}? Please confirm."
                return
            kw: dict = {}
            if re.search(r"\b(by|before|latest|deadline|arrive)\b", t):
                minutes = parse_clock(re.sub(r".*?\b(by|before|latest|deadline|arrive[s]?)\b", "", t, count=1))
                if minutes is not None:
                    kw["arrive_by"] = f"{minutes // 60:02d}:{minutes % 60:02d}"
            if re.search(r"wheelchair|assistance|mobility|disab", t):
                kw["wheelchair_assistance"] = True
            if re.search(r"together|family|kids|children", t):
                kw["keep_group_together"] = True
            if re.search(r"\bdirect\b|non-?stop|no (connection|stop|layover|change)", t):
                kw["direct_only"] = True
            if kw:
                prefs = self.preferences(session, out, **kw)
                views = self.options(session, out)
                noted = ", ".join(
                    s
                    for s in (
                        f"arrive by {prefs['arrive_by']}" if prefs["arrive_by"] else "",
                        "wheelchair assistance" if prefs["wheelchair_assistance"] else "",
                        "keep your group together" if prefs["keep_group_together"] and "keep_group_together" in kw else "",
                        "direct flights only" if prefs["direct_only"] else "",
                    )
                    if s
                )
                current = out.booking.get("itinerary") if out.booking else None
                late = ""
                if prefs["arrive_by"] and current and "+" not in current["arrives"]:
                    if parse_clock(current["arrives"]) > parse_clock(prefs["arrive_by"]):
                        late = f" Your current flight arrives at {current['arrives']}, after that time."
                out.text = f"Noted: {noted}.{late} " + (
                    "Here are flights that fit. Tap one to switch."
                    if views
                    else "No other flight fits those needs right now, so your current plan stays; I can request a refund if you prefer."
                )
                return
            if re.search(r"option|alternative|other flight|another flight|change|earlier|later|rebook|different", t):
                views = self.options(session, out)
                out.text = "Here are the best alternatives right now. Tap one to switch." if views else "There is no better alternative right now; your current plan is the best fit."
                return
            v = self.booking(session, out)
            out.cards.append({"type": "booking", "booking": v})
            out.cards.append({"type": "quick_replies", "items": QUICK_REPLIES})
            out.text = self._summary(v) + " What would you like to do?"
        except ExchangeError as exc:
            out.text = f"Sorry, I couldn't do that: {exc.detail}"

    @staticmethod
    def _summary(v: dict) -> str:
        orig = v["original"]
        base = f"Your flight {orig['flight']} from {v['from_city']} to {v['to_city']} at {orig['departs']} was cancelled."
        it = v["itinerary"]
        if v["status"] == "rebooked" and it:
            return f"{base} You're confirmed on {it['summary']}, arriving {it['arrives']}."
        if v["status"] == "pending_approval" and it:
            return f"{base} Seats are held on {it['summary']}, arriving {it['arrives']}, pending a quick check by our operations team."
        if v["status"] == "refund":
            return f"{base} A refund has been requested."
        if v["status"] == "waitlisted":
            return f"{base} You're on the waitlist: we'll rebook you as soon as flights resume, or you can take a refund now."
        return f"{base} We haven't found a suitable flight yet."

    @staticmethod
    def _outcome_text(r: dict) -> str:
        it = r.get("itinerary")
        if r["outcome"] == "refund":
            return "Done. Your seats are released and a full refund has been requested."
        if r["outcome"] == "pending_approval" and it:
            return f"Your seats on {it['summary']} are held. Our operations team will confirm shortly."
        if it:
            return f"All set! You're confirmed on {it['summary']}, arriving {it['arrives']}."
        return r["status_text"]

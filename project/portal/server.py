"""Nexus Air portal service: serves the airline website and its chatbot API on :8100.

It is a client of the FlightRescue exchange (FLIGHTRESCUE_URL, default http://127.0.0.1:8000) and
holds no recovery logic of its own. Start the exchange first: `python main.py serve`, then
`python main.py portal`.
"""

from __future__ import annotations

import threading
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .chat import Assistant, Reply, Session
from .client import ExchangeError, FlightRescueClient
from .config import settings
from .llm import make_model

STATIC = Path(__file__).resolve().parent / "static"


class DemoRun(BaseModel):
    seed: int = 42
    passengers: int = Field(90, ge=10, le=500)
    high_load: bool = False
    failed_airline: str | None = None
    seat_loss_events: int = Field(0, ge=0, le=4)
    second_disruption: bool = False


class UseRun(BaseModel):
    run_id: str


class Login(BaseModel):
    booking_ref: str = Field(..., min_length=1, max_length=20)


class Select(BaseModel):
    option_id: str


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


class PortalState:
    """The demo's active disruption (run) and the open chat sessions, in memory."""

    def __init__(self, client: FlightRescueClient, assistant: Assistant) -> None:
        self.client = client
        self.assistant = assistant
        self.run_id: str | None = None
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()


def create_app(client: FlightRescueClient | None = None, assistant: Assistant | None = None) -> FastAPI:
    client = client or FlightRescueClient(httpx.Client(base_url=settings.flightrescue_url, timeout=60))
    assistant = assistant or Assistant(client, make_model(settings))
    state = PortalState(client, assistant)
    app = FastAPI(title="Nexus Air portal (FlightRescue demo)")
    app.state.portal = state

    def session_or_404(sid: str) -> Session:
        s = state.sessions.get(sid)
        if s is None:
            raise HTTPException(404, "session expired: reload the page")
        if s.run_id != state.run_id:  # a new disruption was started: the old booking belongs to another run
            s.run_id, s.pnr, s.options, s.pending, s.history = state.run_id, None, {}, None, []
        return s

    def act(fn):
        try:
            return fn()
        except ExchangeError as exc:
            raise HTTPException(exc.status if 400 <= exc.status < 600 else 502, exc.detail) from exc

    # ---------------------------------------------------------------- status and demo control

    @app.get("/portal-api/health")
    def health() -> dict:
        try:
            exchange = client.health()["status"]
        except ExchangeError as exc:
            exchange = exc.detail
        return {
            "portal": "ok",
            "exchange": exchange,
            "chat_mode": assistant.mode,
            "model": settings.llm_model if assistant.mode == "ai" else None,
            "run_id": state.run_id,
        }

    @app.post("/portal-api/demo/start")
    def demo_start(opts: DemoRun) -> dict:
        body = opts.model_dump()
        if not body["failed_airline"]:
            body.pop("failed_airline")
        state.run_id = act(lambda: client.start_run(body))
        return {"run_id": state.run_id}

    @app.post("/portal-api/demo/use")
    def demo_use(u: UseRun) -> dict:
        act(lambda: client.run(u.run_id))
        state.run_id = u.run_id
        return {"run_id": state.run_id}

    @app.get("/portal-api/demo")
    def demo_state() -> dict:
        if not state.run_id:
            return {"run_id": None, "status": None, "bookings": []}
        run = act(lambda: client.run(state.run_id))
        bookings = act(lambda: client.bookings(state.run_id)) if run["status"] == "finished" else []
        return {"run_id": state.run_id, "status": run["status"], "metrics": run.get("metrics") or {}, "bookings": bookings}

    # ---------------------------------------------------------------- sessions

    @app.post("/portal-api/session")
    def new_session() -> dict:
        s = Session(uuid.uuid4().hex, state.run_id)
        with state.lock:
            state.sessions[s.session_id] = s
        return {"session_id": s.session_id, "chat_mode": assistant.mode}

    def reply(r: Reply) -> dict:
        return r.to_dict(assistant.mode)

    @app.post("/portal-api/session/{sid}/login")
    def login(sid: str, body: Login) -> dict:
        s = session_or_404(sid)
        r = Reply()
        act(lambda: assistant.retrieve(s, body.booking_ref, r))
        s.history.append({"role": "user", "content": f"I opened my booking {s.pnr} on the website."})
        s.history.append({"role": "assistant", "content": f"Booking {s.pnr} is open. " + assistant._summary(r.booking)})
        return reply(r)

    @app.get("/portal-api/session/{sid}/booking")
    def booking(sid: str) -> dict:
        s = session_or_404(sid)
        r = Reply()
        act(lambda: assistant.booking(s, r))
        return reply(r)

    @app.get("/portal-api/session/{sid}/options")
    def options(sid: str) -> dict:
        s = session_or_404(sid)
        r = Reply()
        views = act(lambda: assistant.options(s, r))
        r.text = "Here are the best alternatives right now." if views else "No other flight fits your needs right now."
        return reply(r)

    @app.post("/portal-api/session/{sid}/select")
    def select(sid: str, body: Select) -> dict:
        s = session_or_404(sid)
        r = Reply()
        v = act(lambda: assistant.propose(s, body.option_id, r))
        r.text = f"Switch to {v['summary']}, arriving {v['arrives']}?"
        return reply(r)

    @app.post("/portal-api/session/{sid}/refund-request")
    def refund_request(sid: str) -> dict:
        s = session_or_404(sid)
        r = Reply()
        act(lambda: assistant.propose_refund(s, r))
        r.text = "Cancel your new flight and request a full refund?"
        return reply(r)

    @app.post("/portal-api/session/{sid}/confirm")
    def confirm(sid: str) -> dict:
        s = session_or_404(sid)
        r = Reply()
        result = act(lambda: assistant.confirm(s, r, actor="passenger-web"))
        r.text = assistant._outcome_text(result)
        s.history.append({"role": "user", "content": "I confirmed the change using the button on the page."})
        s.history.append({"role": "assistant", "content": r.text})
        return reply(r)

    @app.post("/portal-api/session/{sid}/cancel")
    def cancel(sid: str) -> dict:
        s = session_or_404(sid)
        assistant.cancel(s)
        r = Reply()
        r.text = "No problem, nothing was changed."
        return reply(r)

    @app.post("/portal-api/session/{sid}/chat")
    def chat(sid: str, body: ChatIn) -> dict:
        s = session_or_404(sid)
        return reply(assistant.chat(s, body.message))

    # ---------------------------------------------------------------- website

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()

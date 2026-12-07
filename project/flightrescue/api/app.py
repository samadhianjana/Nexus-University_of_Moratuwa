"""FastAPI backend: starts runs, streams protocol events (SSE) and exposes the approval queue.

The JavaScript dashboard in project/frontend talks to these endpoints.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..config import PRESET_WEIGHTS, ObjectiveWeights, ProtocolConfig
from ..db import get_db
from ..routing import route_profile
from ..simulation import RunOptions, Simulation

app = FastAPI(title="FlightRescue Exchange", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8100", "http://127.0.0.1:8100"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Runs started by this server process (live state). Finished runs are also in the database,
# so they are still available after a restart.
RUNS: dict[str, Simulation] = {}


class RunRequest(BaseModel):
    seed: int = 42
    passengers: int = 90
    high_load: bool = False
    second_disruption: bool = False
    data_source: Literal["synthetic", "bts"] = "synthetic"
    cancellations: int = Field(1, ge=1, le=8)
    failed_airline: str | None = None
    failed_airline_round: int = Field(1, ge=1)
    failed_passenger_fraction: float = Field(0.0, ge=0.0, le=1.0)
    seat_loss_events: int = Field(0, ge=0, le=8)
    inbound_delay_events: int = Field(0, ge=0, le=3)  # booked first legs announced late after round 1
    inbound_delay_minutes: int = Field(60, ge=10, le=600)
    seat_loss_fraction: float = Field(0.5, ge=0.0, le=1.0)
    preferences: Literal["mixed", "strict", "flexible", "direct_pref"] = "mixed"
    priority: Literal["default", "largest_first", "deadline_first", "fifo"] = "default"
    economy_seat_cap: int | None = Field(None, ge=0)
    economy_price_cap: float | None = Field(None, ge=0)
    message_loss_probability: float = Field(0.0, ge=0.0, le=1.0)
    message_delay_seconds: float = Field(0.0, ge=0.0)
    hub_cancellations: int = Field(1, ge=1, le=3)  # flights of different carriers cancelled at once
    outage_minutes: int = Field(0, ge=0, le=120)  # the coordinator is down when the disruption hits
    background_sales_per_minute: float = Field(0.0, ge=0.0, le=0.05)  # other customers buying seats meanwhile
    matching: Literal["optimal", "greedy"] = "optimal"
    max_connections: int = Field(1, ge=0, le=1)  # 1: direct and one-stop alternatives; 0: direct flights only
    safe_connections: bool = True  # prefer connections with time to spare over tight ones
    max_layover_minutes: int | None = Field(None, ge=60, le=24 * 60)  # optional limit on the wait at the hub
    reserve_release: bool = True
    demand_feedback: bool = False
    vouchers: bool = True
    group_splitting: bool = True
    weights_preset: str = "passenger_first"
    weights: dict[str, float] | None = None
    # Unexpected weather (0 = off): share of today's hub departures in the window cancelled; see RunOptions
    weather_cancel_share: float = Field(0.0, ge=0.0, le=1.0)
    weather_window: tuple[int, int] = (8 * 60, 20 * 60)
    weather_passengers_per_flight: int = Field(40, ge=1, le=200)
    weather_clears_at: int = Field(22 * 60, ge=0, le=48 * 60)
    recovery_flights_per_carrier: int = Field(1, ge=0, le=5)
    # Gap 3: each airline's private partner policy, and seats owed from earlier disruptions ("UA->AA": 40)
    airline_policies: dict[str, Literal["accept", "own_first", "refuse"]] = {}
    interline_ledger: dict[str, int] = {}


class Decision(BaseModel):
    approve: bool
    controller: str = "occ"
    note: str = ""


class Modification(BaseModel):
    flight_ids: list[str]  # the controller's replacement itinerary, in flying order
    controller: str = "occ"
    note: str = ""


def _get_run(run_id: str) -> Simulation:
    sim = RUNS.get(run_id)
    if sim is None:
        raise HTTPException(404, f"run {run_id} is not live in this server process")
    return sim


def _stored_run(run_id: str) -> dict:
    row = get_db().get_run(run_id)
    if row is None:
        raise HTTPException(404, f"run {run_id} not found")
    return row


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": __version__, "simulation": True}


@app.get("/api/weights/presets")
def weight_presets() -> dict:
    return {k: v.as_dict() for k, v in PRESET_WEIGHTS.items()}


@app.post("/api/runs")
def start_run(req: RunRequest) -> dict:
    weights = PRESET_WEIGHTS.get(req.weights_preset, ObjectiveWeights())
    if req.weights:
        weights = ObjectiveWeights(**{**weights.as_dict(), **req.weights})
    try:
        sim = Simulation(
            RunOptions(
                seed=req.seed,
                passengers=req.passengers,
                high_load=req.high_load,
                data_source=req.data_source,
                second_disruption=req.second_disruption,
                cancellations=req.cancellations,
                failed_airline=req.failed_airline,
                failed_airline_round=req.failed_airline_round,
                seat_loss_events=req.seat_loss_events,
                inbound_delay_events=req.inbound_delay_events,
                inbound_delay_minutes=req.inbound_delay_minutes,
                seat_loss_fraction=req.seat_loss_fraction,
                preferences=req.preferences,
                failed_passenger_fraction=req.failed_passenger_fraction,
                hub_cancellations=req.hub_cancellations,
                outage_minutes=req.outage_minutes,
                weather_cancel_share=req.weather_cancel_share,
                weather_window=req.weather_window,
                weather_passengers_per_flight=req.weather_passengers_per_flight,
                weather_clears_at=req.weather_clears_at,
                recovery_flights_per_carrier=req.recovery_flights_per_carrier,
                airline_policies=dict(req.airline_policies),
                interline_ledger=dict(req.interline_ledger),
                weights=weights,
                protocol=ProtocolConfig(
                    priority=req.priority,
                    economy_seat_cap=req.economy_seat_cap,
                    economy_price_cap=req.economy_price_cap,
                    message_loss_probability=req.message_loss_probability,
                    message_delay_seconds=req.message_delay_seconds,
                    background_sales_per_minute=req.background_sales_per_minute,
                    matching=req.matching,
                    max_connections=req.max_connections,
                    safe_connections=req.safe_connections,
                    max_layover_minutes=req.max_layover_minutes,
                    reserve_release=req.reserve_release,
                    demand_feedback=req.demand_feedback,
                    vouchers=req.vouchers,
                    group_splitting=req.group_splitting,
                ),
            ),
            db=get_db(),
            source="api",
        )
    except (FileNotFoundError, ValueError) as exc:  # e.g. real-flight data requested but not downloaded
        raise HTTPException(400, str(exc)) from exc
    RUNS[sim.run_id] = sim
    threading.Thread(target=sim.run, daemon=True).start()
    return {"run_id": sim.run_id}


@app.get("/api/runs")
def list_runs(limit: int = 50) -> list[dict]:
    """Run history from the database, newest first."""
    return get_db().list_runs(limit)


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    sim = RUNS.get(run_id)
    if sim is not None and sim.status in ("created", "running"):
        return {
            "run_id": run_id,
            "status": sim.status,
            "metrics": sim.metrics,
            "assignments": [a.to_dict() for a in sim.coordinator.assignments.values()],
        }
    row = _stored_run(run_id)
    return {
        "run_id": run_id,
        "status": row["status"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
        "seed": row["seed"],
        "passengers": row["passengers"],
        "options": row["options"],
        "metrics": row["metrics"],
        "assignments": get_db().get_assignments(run_id),
        "error": row["error"],
    }


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str) -> dict:
    _stored_run(run_id)
    get_db().delete_run(run_id)
    RUNS.pop(run_id, None)
    return {"ok": True}


@app.get("/api/runs/{run_id}/events")
async def stream_events(run_id: str) -> StreamingResponse:
    """Server-Sent Events stream of every protocol message in the run."""
    sim = _get_run(run_id)

    async def gen():
        cursor = 0
        while True:
            batch = sim.bus.events_since(cursor)
            for msg in batch:
                yield f"data: {msg.model_dump_json()}\n\n"
            cursor += len(batch)
            if sim.status in ("finished", "failed") and not sim.bus.events_since(cursor):
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.2)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/runs/{run_id}/trace")
def download_trace(run_id: str) -> Response:
    """The run's full protocol message log as JSON Lines (one message per line), as a file download."""
    sim = RUNS.get(run_id)
    if sim is not None:
        body = "".join(m.model_dump_json() + "\n" for m in sim.bus.events_since(0))
    else:
        path = _stored_run(run_id).get("trace_path")
        if not path or not Path(path).is_file():
            raise HTTPException(404, f"no trace was recorded for run {run_id}")
        body = Path(path).read_text(encoding="utf-8")
    return Response(
        body,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{run_id}.jsonl"'},
    )


@app.get("/api/runs/{run_id}/approvals")
def list_approvals(run_id: str) -> list[dict]:
    sim = RUNS.get(run_id)
    if sim is not None:
        return [r.to_dict() for r in sim.approvals.list()]
    _stored_run(run_id)
    return get_db().list_approvals(run_id)


@app.post("/api/runs/{run_id}/approvals/{approval_id}")
def decide(run_id: str, approval_id: str, d: Decision) -> dict:
    # Decisions need the live seat holds, so only runs in this server process can be decided.
    sim = _get_run(run_id)
    if not sim.coordinator.decide(approval_id, d.approve, d.controller, d.note):
        raise HTTPException(409, "approval not pending or not found")
    sim.refresh_results()  # record the decision, the updated assignment and the new metrics
    return {"ok": True}


@app.post("/api/runs/{run_id}/approvals/{approval_id}/modify")
def modify(run_id: str, approval_id: str, m: Modification) -> dict:
    """Controller replaces the proposed plan. It is checked and committed like any other plan."""
    sim = _get_run(run_id)
    ok, message = sim.coordinator.modify(approval_id, m.flight_ids, m.controller, m.note)
    if not ok:
        raise HTTPException(409, message)
    sim.refresh_results()
    return {"ok": True, "message": message}


class PolicyChange(BaseModel):
    policy: Literal["accept", "own_first", "refuse"]


@app.post("/api/runs/{run_id}/airlines/{carrier}/policy")
def change_airline_policy(run_id: str, carrier: str, p: PolicyChange) -> dict:
    """Gap 3: an airline changes its own partner policy during a live run. Groups it refused are renegotiated
    at once (second chance); the result shows how many."""
    sim = _get_run(run_id)
    if sim.status != "finished":
        raise HTTPException(409, "the recovery is still running")
    try:
        retried = sim.set_airline_policy(carrier.upper(), p.policy)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {
        "ok": True,
        "renegotiated": retried,
        "passengers_rescued_second_chance": sim.metrics.get("passengers_rescued_second_chance", 0),
        "metrics": sim.metrics,
    }


# ---------------------------------------------------------------------- passenger self-service
# Used by the airline portal (project/portal), a separate service. Each call acts for one booking (PNR) of a
# live run, through the same protocol as the negotiation: fresh airline offers, the passenger agent's own
# filter, an atomic hold, the verifier, and the controller above the cost threshold.


class Preferences(BaseModel):
    deadline: int | None = Field(None, ge=0, le=72 * 60)  # latest acceptable arrival, minutes from midnight
    accessibility: bool | None = None
    keep_together: bool | None = None
    overnight_ok: bool | None = None
    prefers_refund: bool | None = None
    max_connections: int | None = Field(None, ge=0, le=1)  # changes of plane accepted: 0 = direct flights only
    clear_deadline: bool = False  # set to drop an earlier deadline


class Choice(BaseModel):
    flight_ids: list[str]
    actor: str = "passenger"


def _clock(minutes: int) -> str:
    day, rest = divmod(int(minutes), 24 * 60)
    return f"{rest // 60:02d}:{rest % 60:02d}" + (f" +{day}" if day else "")


def _flight_view(sim: Simulation, fid: str) -> dict:
    f = sim.scenario.flights.get(fid)
    if f is None:
        return {"flight_id": fid}
    return {
        "flight_id": f.flight_id,
        "carrier": f.carrier,
        "origin": f.origin,
        "dest": f.dest,
        "dep": f.dep,
        "arr": f.arr,
        "dep_time": _clock(f.dep),
        "arr_time": _clock(f.arr),
        "cancelled": f.cancelled,
    }


def _itinerary_view(sim: Simulation, it: dict | None, size: int) -> dict | None:
    if not it:
        return None
    return {
        "flight_ids": it["flight_ids"],
        "legs": [_flight_view(sim, fid) for fid in it["flight_ids"]],
        "arrival": it["arrival"],
        "arrival_time": _clock(it["arrival"]),
        "connections": len(it["flight_ids"]) - 1,
        # direct or transit, where it stops, how long each change of plane is, and whether one is tight
        "route": route_profile(it["flight_ids"], sim.scenario.flights, sim.coordinator.airport.mct),
        "price_per_seat": round(it.get("price", 0.0), 2),
        "total_price": round(it.get("price", 0.0) * size, 2),
    }


def _live_finished(run_id: str) -> Simulation:
    sim = _get_run(run_id)
    if sim.status != "finished":
        raise HTTPException(409, "recovery is still running; try again in a moment")
    return sim


def _group_or_404(sim: Simulation, pnr: str):
    agent = sim.passengers.get(pnr.upper())
    if agent is None:
        raise HTTPException(404, f"booking {pnr} not found in run {sim.run_id}")
    return agent.group


def _booking(sim: Simulation, pnr: str) -> dict:
    g = _group_or_404(sim, pnr)
    a = sim.coordinator.assignments.get(g.pnr)
    ad = a.to_dict() if a else None
    pending = [r.to_dict() for r in sim.approvals.list("pending") if r.pnr == g.pnr]
    threshold = sim.opts.protocol.human_approval_cost_threshold
    return {
        "run_id": sim.run_id,
        "run_status": sim.status,
        "pnr": g.pnr,
        "passengers": g.size,
        "origin": g.origin,
        "dest": g.dest,
        "priority_class": g.priority_class,
        "original_flight": _flight_view(sim, g.original_flight),
        "scheduled_arrival_time": _clock(g.scheduled_arrival),
        "preferences": {
            "deadline": g.deadline,
            "deadline_time": _clock(g.deadline) if g.deadline is not None else None,
            "accessibility": g.accessibility,
            "keep_together": g.keep_together,
            "overnight_ok": g.overnight_ok,
            "prefers_refund": g.prefers_refund,
            "max_connections": g.max_connections,
        },
        "assignment": None
        if ad is None
        else {
            "status": ad["status"],
            "note": ad["note"],
            "delay_minutes": ad["delay_minutes"],
            "itinerary": _itinerary_view(sim, ad["itinerary"], g.size),
            "parts": [{"size": p["size"], "itinerary": _itinerary_view(sim, p["itinerary"], p["size"])} for p in ad["parts"]],
        },
        "pending_approval": pending[0] if pending else None,
        "approval_threshold": threshold,
    }


@app.get("/api/runs/{run_id}/passengers")
def list_bookings(run_id: str, limit: int = 200) -> list[dict]:
    """Bookings of a live run, for the portal's demo panel."""
    sim = _get_run(run_id)
    out = []
    for pnr, agent in list(sim.passengers.items())[:limit]:
        a = sim.coordinator.assignments.get(pnr)
        g = agent.group
        out.append(
            {
                "pnr": pnr,
                "passengers": g.size,
                "status": a.status if a else "waiting",
                "accessibility": g.accessibility,
                "deadline_time": _clock(g.deadline) if g.deadline is not None else None,
            }
        )
    return out


@app.get("/api/runs/{run_id}/passengers/{pnr}")
def get_booking(run_id: str, pnr: str) -> dict:
    return _booking(_get_run(run_id), pnr)


@app.post("/api/runs/{run_id}/passengers/{pnr}/preferences")
def set_preferences(run_id: str, pnr: str, p: Preferences) -> dict:
    sim = _live_finished(run_id)
    g = _group_or_404(sim, pnr)
    changes = {k: v for k, v in p.model_dump().items() if v is not None and k != "clear_deadline"}
    if p.clear_deadline:
        changes["deadline"] = None
    sim.coordinator.update_preferences(g.pnr, changes)
    return _booking(sim, g.pnr)


@app.get("/api/runs/{run_id}/passengers/{pnr}/options")
def passenger_options(run_id: str, pnr: str, limit: int = 3) -> dict:
    sim = _live_finished(run_id)
    g = _group_or_404(sim, pnr)
    options = sim.coordinator.passenger_options(g.pnr, limit=max(1, min(limit, 6)))
    threshold = sim.opts.protocol.human_approval_cost_threshold
    views = []
    for it in options:
        v = _itinerary_view(sim, it, g.size)
        v["delay_minutes"] = max(0, it["arrival"] - g.scheduled_arrival)
        v["needs_approval"] = it["price"] * g.size > threshold
        views.append(v)
    return {"pnr": g.pnr, "options": views}


@app.post("/api/runs/{run_id}/passengers/{pnr}/choose")
def choose_option(run_id: str, pnr: str, c: Choice) -> dict:
    sim = _live_finished(run_id)
    g = _group_or_404(sim, pnr)
    ok, status = sim.coordinator.passenger_rebook(g.pnr, c.flight_ids, c.actor)
    if not ok:
        raise HTTPException(409, status)
    sim.refresh_results()
    return {"ok": True, "status": status, "booking": _booking(sim, g.pnr)}


@app.post("/api/runs/{run_id}/passengers/{pnr}/refund")
def request_refund(run_id: str, pnr: str) -> dict:
    sim = _live_finished(run_id)
    g = _group_or_404(sim, pnr)
    sim.coordinator.passenger_refund(g.pnr)
    sim.refresh_results()
    return {"ok": True, "booking": _booking(sim, g.pnr)}


@app.get("/api/benchmark")
def benchmark(seeds: int = 5, passengers: int = 90) -> dict:
    """Small on-demand benchmark. The full matrix is run offline with `python main.py benchmark`."""
    from ..evaluation.runner import run_benchmark, summarise

    rows = run_benchmark(list(range(seeds)), passengers, db=get_db())
    return {"rows": rows, "summary": summarise(rows)}


@app.get("/api/benchmark/latest")
def latest_benchmark() -> dict:
    """Most recent stored benchmark (e.g. one run offline with `python main.py benchmark`)."""
    from ..evaluation.runner import comparisons, headline_scenario, summarise, summarise_by_scenario

    rows = get_db().latest_benchmark()
    if not rows:
        return {"rows": [], "summary": {}, "by_scenario": {}, "comparisons": {}}
    return {
        "rows": rows,
        "summary": summarise(rows, scenario=headline_scenario(rows)),  # the default scenario, as before
        "by_scenario": summarise_by_scenario(rows),
        "comparisons": comparisons(rows),  # flightrescue vs each method: mean difference, 95% interval, p-value
    }


# Serve the built JavaScript dashboard (project/frontend/dist) if present.
_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")

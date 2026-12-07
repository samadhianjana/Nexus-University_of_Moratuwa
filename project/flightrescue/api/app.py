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
from ..simulation import RunOptions, Simulation

app = FastAPI(title="FlightRescue Exchange", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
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
    seat_loss_fraction: float = Field(0.5, ge=0.0, le=1.0)
    preferences: Literal["mixed", "strict", "flexible"] = "mixed"
    priority: Literal["default", "largest_first", "deadline_first", "fifo"] = "default"
    economy_seat_cap: int | None = Field(None, ge=0)
    economy_price_cap: float | None = Field(None, ge=0)
    message_loss_probability: float = Field(0.0, ge=0.0, le=1.0)
    message_delay_seconds: float = Field(0.0, ge=0.0)
    hub_cancellations: int = Field(1, ge=1, le=3)  # flights of different carriers cancelled at once
    outage_minutes: int = Field(0, ge=0, le=120)  # the coordinator is down when the disruption hits
    background_sales_per_minute: float = Field(0.0, ge=0.0, le=0.05)  # other customers buying seats meanwhile
    matching: Literal["optimal", "greedy"] = "optimal"
    reserve_release: bool = True
    demand_feedback: bool = False
    vouchers: bool = True
    group_splitting: bool = True
    weights_preset: str = "passenger_first"
    weights: dict[str, float] | None = None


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
                seat_loss_fraction=req.seat_loss_fraction,
                preferences=req.preferences,
                failed_passenger_fraction=req.failed_passenger_fraction,
                hub_cancellations=req.hub_cancellations,
                outage_minutes=req.outage_minutes,
                weights=weights,
                protocol=ProtocolConfig(
                    priority=req.priority,
                    economy_seat_cap=req.economy_seat_cap,
                    economy_price_cap=req.economy_price_cap,
                    message_loss_probability=req.message_loss_probability,
                    message_delay_seconds=req.message_delay_seconds,
                    background_sales_per_minute=req.background_sales_per_minute,
                    matching=req.matching,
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

"""FIFO / manual-rules baseline: central, fixed priority, earliest-arrival itinerary."""

from __future__ import annotations

from ..data.generator import Scenario
from ..evaluation.metrics import compute_metrics
from ..graph import build_flight_graph, candidate_itineraries
from ..models import Assignment, Itinerary


def solve(sc: Scenario) -> dict:
    disrupted = sc.flights[sc.disrupted_flight]
    disrupted.cancelled = True
    original = disrupted.carrier
    free = {fid: f.seats_free for fid, f in sc.flights.items()}
    g = build_flight_graph(sc.flights.values())

    def conn_ok(a, b):
        return b.dep - a.arr >= sc.min_connection.get(a.dest, 60)

    assignments: dict[str, Assignment] = {}
    for pnr in sorted(sc.groups):  # first come, first served
        grp = sc.groups[pnr]
        if grp.prefers_refund:
            assignments[pnr] = Assignment(pnr, "refund")
            continue
        for legs in candidate_itineraries(g, grp.origin, grp.dest, disrupted.dep, conn_ok):
            if any(f.carrier != original and sc.interline.get((original, f.carrier), "none") == "none" for f in legs):
                continue
            if all(free[f.flight_id] >= grp.size for f in legs):
                for f in legs:
                    free[f.flight_id] -= grp.size
                it = Itinerary(pnr, [f.flight_id for f in legs], legs[-1].arr, [f.carrier for f in legs])
                assignments[pnr] = Assignment(pnr, "rebooked", it, max(0, it.arrival - grp.scheduled_arrival))
                break
        else:
            assignments[pnr] = Assignment(pnr, "stranded")
    return compute_metrics(sc.groups, assignments, [], messages=0)

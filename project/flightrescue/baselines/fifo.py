"""FIFO / manual-rules baseline: central, fixed priority, earliest-arrival itinerary.

Groups are served in booking-reference order and each takes the earliest-arriving legal itinerary
that still has seats. It follows the same hard rules as every other method (interline permission,
connection times, deadlines, assisted travel, refunds) but never compares options or looks ahead.
"""

from __future__ import annotations

from ..data.generator import Scenario
from ..models import Assignment
from .common import Planner, free_seats


def solve(sc: Scenario) -> dict:
    planner = Planner(sc)
    free = free_seats(sc)
    assignments: dict[str, Assignment] = {}
    for pnr in sorted(sc.groups):  # first come, first served
        grp = sc.groups[pnr]
        if grp.prefers_refund:
            assignments[pnr] = Assignment(pnr, "refund")
            continue
        for it in planner.options(grp):  # earliest arrival first
            if all(free[f] >= grp.size for f in it.flight_ids):
                for f in it.flight_ids:
                    free[f] -= grp.size
                assignments[pnr] = planner.rebooked(grp, it)
                break
        else:
            assignments[pnr] = Assignment(pnr, "stranded")
    return planner.metrics(assignments)

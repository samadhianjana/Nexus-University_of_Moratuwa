"""FIFO / manual-rules baseline: central, fixed priority, earliest-arrival itinerary.

Groups are served in booking-reference order and each takes the earliest-arriving legal itinerary
that still has seats. It follows the same hard rules as every other method (interline permission,
connection times, deadlines, assisted travel, refunds) but never compares options or looks ahead.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..data.generator import Scenario
from ..models import Assignment
from .common import Planner, sellable_seats


def plan(sc: Scenario, planner: Planner, free: dict[str, int], pnrs: Iterable[str] | None = None) -> dict[str, Assignment]:
    """Assignments for `pnrs` (default: every group) on the seats in `free`, which is not changed."""
    free = dict(free)
    assignments: dict[str, Assignment] = {}
    for pnr in sorted(sc.groups if pnrs is None else pnrs):  # first come, first served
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
    return assignments


def solve(sc: Scenario) -> dict:
    planner = Planner(sc)
    return planner.metrics(plan(sc, planner, sellable_seats(sc)))

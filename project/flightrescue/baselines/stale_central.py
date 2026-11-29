"""Central optimiser working from stale or partial data (the realistic centralised comparison).

A central planner usually works from an inventory snapshot that is a few minutes old, and partner
airlines often do not share their inventory at all. This baseline runs the oracle's optimiser on such a
view, then replays the plan against the true seats and counts what no longer works.

* Staleness: since the snapshot, seats were sold on every flight (about 1% of capacity per minute, drawn
  at random from the scenario seed). The snapshot still shows those seats as free.
* Hidden inventory: each partner airline's flight is hidden from the planner with probability
  `hidden_fraction`, so it cannot plan onto it.
* Replay: groups are confirmed in booking-reference order against the true free seats. A group whose
  planned seats have gone is stranded. It is not re-planned, because the central system only learns of
  the failure after the fact.

The result carries one extra key, `replay_failures`: the groups the plan could not deliver.
"""

from __future__ import annotations

import random

from ..data.generator import Scenario
from ..models import Assignment
from . import oracle
from .common import Planner, free_seats

SALES_PER_MINUTE = 0.01  # share of a flight's capacity sold per minute


def solve(
    sc: Scenario, staleness_minutes: int = 10, hidden_fraction: float = 0.3, time_limit_s: float = 10.0
) -> dict:
    planner = Planner(sc)
    rng = random.Random(sc.seed * 7919 + 13)
    true_free = free_seats(sc)

    snapshot: dict[str, int] = {}
    hidden: set[str] = set()
    for fid in sorted(sc.flights):  # sorted: the draws do not depend on dict order
        f = sc.flights[fid]
        sold = rng.randint(0, 2 * round(SALES_PER_MINUTE * f.capacity * staleness_minutes))
        snapshot[fid] = true_free[fid] + sold
        if f.carrier != planner.original and rng.random() < hidden_fraction:
            hidden.add(fid)

    planned, _ = oracle.plan(sc, planner, free=snapshot, time_limit_s=time_limit_s, visible=lambda f: f.flight_id not in hidden)

    assignments: dict[str, Assignment] = {}
    failures = 0
    left = dict(true_free)
    for pnr in sorted(planned):
        a = planned[pnr]
        if a.status != "rebooked":
            assignments[pnr] = a
            continue
        size = sc.groups[pnr].size
        if all(left[f] >= size for f in a.itinerary.flight_ids):
            for f in a.itinerary.flight_ids:
                left[f] -= size
            assignments[pnr] = a
        else:
            failures += 1
            assignments[pnr] = Assignment(pnr, "stranded", note="planned seats were no longer available")
    metrics = planner.metrics(assignments)
    metrics["replay_failures"] = failures
    return metrics

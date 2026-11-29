"""Central optimiser working from stale or partial data (the realistic centralised comparison).

A central planner usually works from an inventory snapshot that is a few minutes old, and partner
airlines often do not share their inventory at all. This baseline runs the oracle's optimiser on such a
view, then replays the plan against the true seats and counts what no longer works.

* Staleness: since the snapshot, seats were sold on every flight (about 1% of capacity per minute, drawn
  at random from the scenario seed). The snapshot still shows those seats as free.
* Hidden inventory: each partner airline's flight is hidden from the planner with probability
  `hidden_fraction`, so it cannot plan onto it.
* Replay: groups are confirmed in booking-reference order against the true sellable seats. A group whose
  planned seats have gone is stranded: the central system only learns of the failure after the fact.
* Retry (`retries`, the `stale_central_retry` method): the groups that failed are planned again on a new
  snapshot, just as stale, taken after the confirmed bookings, up to `retries` times. Each retry is
  recomputation the federated system does not need; `Planner.passengers_replanned` counts it.

The result carries one extra key, `replay_failures`: the groups the plan could not deliver in the end.
"""

from __future__ import annotations

import random
from collections.abc import Iterable

from ..data.generator import Scenario
from ..models import Assignment
from . import oracle
from ..config import MARKET_SALES_PER_MINUTE
from .common import Planner, sellable_seats

SALES_PER_MINUTE = MARKET_SALES_PER_MINUTE  # share of a flight's capacity sold per minute (config.py)
REPLAY_FAILED = "planned seats were no longer available"


def _sold(rng: random.Random, capacity: int, staleness_minutes: int, rate: float | None = None) -> int:
    return rng.randint(0, 2 * round((SALES_PER_MINUTE if rate is None else rate) * capacity * staleness_minutes))


def plan(
    sc: Scenario,
    planner: Planner,
    free: dict[str, int],
    pnrs: Iterable[str] | None = None,
    staleness_minutes: int = 10,
    hidden_fraction: float = 0.3,
    time_limit_s: float = 10.0,
    retries: int = 0,
    sales_per_minute: float | None = None,
) -> dict[str, Assignment]:
    """Plan `pnrs` (default: every group) on a stale, partly hidden view of `free` (the true seats), then
    confirm the plan against `free`. Groups whose seats had gone are retried up to `retries` times, then
    stranded with note REPLAY_FAILED."""
    rng = random.Random(sc.seed * 7919 + 13)
    snapshot: dict[str, int] = {}
    hidden: set[str] = set()
    for fid in sorted(sc.flights):  # sorted: the draws do not depend on dict order
        f = sc.flights[fid]
        snapshot[fid] = free.get(fid, 0) + _sold(rng, f.capacity, staleness_minutes, sales_per_minute)
        if f.carrier != planner.original and rng.random() < hidden_fraction:
            hidden.add(fid)  # a partner that does not share stays hidden on every retry
    planner.hidden_flights = hidden  # for the inventory-revealed metric

    assignments: dict[str, Assignment] = {}
    left = dict(free)  # true seats still free after the confirmed bookings
    todo = sorted(sc.groups if pnrs is None else pnrs)
    for attempt in range(retries + 1):
        if attempt:  # a new snapshot of what is left, as stale as the first
            retry_rng = random.Random(sc.seed * 7919 + 13 + 104729 * attempt)
            snapshot = {fid: left.get(fid, 0) + _sold(retry_rng, sc.flights[fid].capacity, staleness_minutes, sales_per_minute) for fid in sorted(sc.flights)}
        planned, _ = oracle.plan(
            sc, planner, free=snapshot, time_limit_s=time_limit_s, visible=lambda f: f.flight_id not in hidden, pnrs=todo
        )
        failed: list[str] = []
        for pnr in sorted(planned):
            a = planned[pnr]
            if a.status != "rebooked":
                assignments[pnr] = a
                continue
            size = sc.groups[pnr].size
            if all(left.get(f, 0) >= size for f in a.itinerary.flight_ids):
                for f in a.itinerary.flight_ids:
                    left[f] -= size
                assignments[pnr] = a
            else:
                failed.append(pnr)
        if not failed or attempt == retries:
            for pnr in failed:
                assignments[pnr] = Assignment(pnr, "stranded", note=REPLAY_FAILED)
            break
        planner.passengers_replanned += sum(sc.groups[p].size for p in failed)
        todo = failed
    return assignments


def replay_failures(assignments: dict[str, Assignment]) -> int:
    return sum(a.note == REPLAY_FAILED for a in assignments.values())


def solve(
    sc: Scenario, staleness_minutes: int = 10, hidden_fraction: float = 0.3, time_limit_s: float = 10.0, retries: int = 0
) -> dict:
    planner = Planner(sc)
    assignments = plan(sc, planner, sellable_seats(sc), None, staleness_minutes, hidden_fraction, time_limit_s, retries)
    metrics = planner.metrics(assignments)
    metrics["replay_failures"] = replay_failures(assignments)
    return metrics

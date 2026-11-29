"""Status-quo baseline: every disrupted airline plans its own passengers alone, with no exchange.

This is how recovery works today. There is no global planner: each airline's own recovery system rebooks its
own passengers, onto its own flights and onto partners' published availability, without knowing what the other
airlines are planning at the same time. In a single-carrier disruption it is the same as the single agent. In a
hub-wide disruption (several carriers cancelled at once) the airlines plan onto the same partner seats:

* Plan: each airline runs the single-agent planner for its own groups on the same view of the sellable seats.
* Book: the bookings reach the partners interleaved (each airline's groups in its priority order, airlines in
  turn). A booking whose seats another airline already took fails.
* Retry: each airline replans its failed groups on the seats that are actually left, up to `retries` times.
  Every retry counts in `Planner.passengers_replanned`; what still fails is stranded.

Wrap it with `with_passenger_confirmation` (as the runner does) for the public view of passengers.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import zip_longest

from ..data.generator import Scenario
from ..models import Assignment
from . import single_agent
from .common import Planner, sellable_seats

FAILED = "seats taken by another airline's recovery"


def plan(sc: Scenario, planner: Planner, free: dict[str, int], pnrs: Iterable[str] | None = None, retries: int = 2) -> dict[str, Assignment]:
    todo = sorted(sc.groups if pnrs is None else pnrs)
    left = dict(free)
    out: dict[str, Assignment] = {}
    for attempt in range(retries + 1):
        by_carrier: dict[str, list[str]] = {}
        for pnr in todo:
            by_carrier.setdefault(planner.carrier_of(pnr), []).append(pnr)
        # every airline plans on the same picture of the seats, unaware of the others
        plans = {c: single_agent.plan(sc, planner, left, ps) for c, ps in sorted(by_carrier.items())}
        queues = [
            sorted(p.items(), key=lambda kv: single_agent.priority_key(sc.groups[kv[0]]))
            for _, p in sorted(plans.items())
        ]
        failed: list[str] = []
        for batch in zip_longest(*queues):
            for item in batch:
                if item is None:
                    continue
                pnr, a = item
                if a.status != "rebooked":
                    out[pnr] = a
                    continue
                size = sc.groups[pnr].size
                if all(left.get(f, 0) >= size for f in a.itinerary.flight_ids):
                    for f in a.itinerary.flight_ids:
                        left[f] -= size
                    out[pnr] = a
                else:
                    failed.append(pnr)
        if not failed or attempt == retries:
            for pnr in failed:
                out[pnr] = Assignment(pnr, "stranded", note=FAILED)
            break
        planner.passengers_replanned += sum(sc.groups[p].size for p in failed)
        todo = failed
    return out


def solve(sc: Scenario) -> dict:
    planner = Planner(sc)
    return planner.metrics(plan(sc, planner, sellable_seats(sc)))

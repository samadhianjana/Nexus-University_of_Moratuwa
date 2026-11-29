"""The federated simulation's stress events, replayed on the central methods (the baselines).

Without this, extra cancellations, seat loss and a failed airline only happened to the federated system, so
the benchmark could not compare methods under the very conditions the hypothesis is about (proposal 5.5).
Each event follows the simulation's own rule (simulation.py), so every method faces the same disruption:

* Failed airline: its reservation system does not answer, so nobody can book its seats. A central planner
  cannot plan onto them either.
* Seat loss: after the first plan, the busiest flights in that plan (by passengers) lose all their spare
  seats plus `seat_loss_fraction` of the seats the plan put on them. The most recently planned groups are
  bumped until the flight fits (last in, first out, as in holds.py) and the method replans them.
* Extra cancellations: the flight carrying the most rebooked groups is cancelled, and the method replans
  the groups that were on it, on what is left. Repeated until `cancellations` flights are cancelled.

Message loss and delay only exist in a message protocol. A central planner reads one database, so those
scenarios leave the baselines unchanged; the comparison then shows what the protocol costs.

Seats: every method except the oracle may book only what airlines sell (free seats minus each airline's private
reserve), as in the federated system. Seat loss and bumping work on the true free seats, as in holds.py.

A failed airline is down from the start for the central methods (`failed_airline_round` is ignored): a
central plan is made in one step, so there is no later round to fail in.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, fields
from typing import Callable, Iterable

from ..config import MARKET_SALES_PER_MINUTE
from ..baselines.common import Planner, free_seats, reserves
from ..data.generator import Scenario
from ..models import Assignment

# (scenario, planner, true free seats, groups to plan or None for all) -> assignments for those groups
PlanFn = Callable[[Scenario, Planner, dict[str, int], Iterable[str] | None], dict[str, Assignment]]


@dataclass
class StressEvents:
    cancellations: int = 1
    seat_loss_events: int = 0
    seat_loss_fraction: float = 0.5
    failed_airline: str | None = None
    # Central outage: the planning system is down for `outage_minutes` when the disruption hits. Recovery starts
    # only after it, while the market sells seats (`outage_sales_per_minute` of capacity) and flights depart.
    outage_minutes: int = 0
    outage_sales_per_minute: float = MARKET_SALES_PER_MINUTE

    @classmethod
    def from_options(cls, options: dict) -> "StressEvents":
        """The events among a scenario's RunOptions fields (other options do not apply to central methods)."""
        names = {f.name for f in fields(cls)}
        ev = cls(**{k: v for k, v in options.items() if k in names})
        if options.get("second_disruption"):
            ev.cancellations = max(ev.cancellations, 2)
        return ev


def market_sales(sc: Scenario, minutes: float, rate: float, rng: random.Random) -> dict[str, int]:
    """Seats other customers buy on each flight over `minutes` (mean rate x capacity x minutes, drawn as in
    the stale-data planner). Shared by the central outage and the federated failover."""
    out: dict[str, int] = {}
    for fid in sorted(sc.flights):
        f = sc.flights[fid]
        if not f.cancelled:
            out[fid] = rng.randint(0, 2 * round(rate * f.capacity * minutes))
    return out


def remaining_seats(sc: Scenario, free: dict[str, int], assignments: dict[str, Assignment]) -> dict[str, int]:
    """Seats still free once the rebooked groups in `assignments` have theirs."""
    left = dict(free)
    for a in assignments.values():
        if a.status == "rebooked" and a.itinerary:
            for fid in a.itinerary.flight_ids:
                left[fid] -= sc.groups[a.pnr].size
    return {fid: max(0, n) for fid, n in left.items()}


class _Seats:
    """True free seats (what seat loss and bumping work on, as in holds.py) and the reserve each airline keeps
    back, which the method may not book (zero for the oracle)."""

    def __init__(self, free: dict[str, int], reserve: dict[str, int]) -> None:
        self.free = free
        self.reserve = reserve

    def bookable(self, sc: Scenario, assignments: dict[str, Assignment]) -> dict[str, int]:
        left = remaining_seats(sc, self.free, assignments)
        return {fid: max(0, n - self.reserve.get(fid, 0)) for fid, n in left.items()}


def _on_flight(assignments: dict[str, Assignment], fid: str) -> list[str]:
    """Rebooked groups whose itinerary uses `fid`, in the order they were planned."""
    return [p for p, a in assignments.items() if a.status == "rebooked" and a.itinerary and fid in a.itinerary.flight_ids]


def _replan(sc: Scenario, planner: Planner, plan: PlanFn, seats: _Seats, assignments: dict, pnrs: list[str]) -> None:
    for p in pnrs:
        assignments[p] = Assignment(p, "stranded")  # releases its seats before the replan
    if pnrs:
        planner.passengers_replanned += sum(sc.groups[p].size for p in pnrs)
        assignments.update(plan(sc, planner, seats.bookable(sc, assignments), pnrs))


def _lose_seats(sc: Scenario, planner: Planner, plan: PlanFn, seats: _Seats, assignments: dict, ev: StressEvents) -> None:
    free = seats.free
    bumped: list[str] = []
    hit: set[str] = set()
    for _ in range(ev.seat_loss_events):
        load: Counter = Counter()
        for p, a in assignments.items():
            if a.status == "rebooked" and a.itinerary and p not in bumped:
                for fid in a.itinerary.flight_ids:
                    if fid not in hit:
                        load[fid] += sc.groups[p].size
        if not load:
            break
        fid, booked = load.most_common(1)[0]
        hit.add(fid)
        lost = remaining_seats(sc, free, assignments)[fid] + max(1, int(booked * ev.seat_loss_fraction))
        sc.flights[fid].capacity -= lost  # the verifier's capacity audit sees the smaller aircraft
        free[fid] = max(0, free[fid] - lost)
        on_board = [p for p in _on_flight(assignments, fid) if p not in bumped]
        used = sum(sc.groups[p].size for p in on_board)
        for p in reversed(on_board):  # last in, first out
            if used <= free[fid]:
                break
            used -= sc.groups[p].size
            bumped.append(p)
            assignments[p] = Assignment(p, "stranded")
    _replan(sc, planner, plan, seats, assignments, bumped)


def run_central(
    sc: Scenario, plan: PlanFn, ev: StressEvents | None = None, respect_reserves: bool = True
) -> tuple[dict[str, Assignment], Planner]:
    """Plan every group with `plan`, then apply the stress events in the simulation's order (seat loss
    during the first recovery, then each extra cancellation). Changes `sc` (cancellations, capacities).

    `respect_reserves`: the method may not book the seats airlines keep back, like the federated system
    (False only for the full-information oracle).

    Returns the final assignments and the planner, whose `metrics` scores them and whose
    `passengers_replanned` counts the passengers planned again after an event or a failed booking.
    """
    ev = ev or StressEvents()
    planner = Planner(sc)
    seats = _Seats(free_seats(sc), reserves(sc) if respect_reserves else {})
    if ev.failed_airline:
        for fid, f in sc.flights.items():
            if f.carrier == ev.failed_airline:
                seats.free[fid] = 0
    if ev.outage_minutes > 0:
        sold = market_sales(sc, ev.outage_minutes, ev.outage_sales_per_minute, random.Random(sc.seed * 613 + 5))
        for fid, n in sold.items():
            seats.free[fid] = max(0, seats.free.get(fid, 0) - n)
        planner.not_before += ev.outage_minutes  # flights that left during the outage are gone
    assignments = dict(plan(sc, planner, seats.bookable(sc, {}), None))
    if ev.seat_loss_events > 0:
        _lose_seats(sc, planner, plan, seats, assignments, ev)
    for _ in range(ev.cancellations - 1):
        used = Counter(
            fid for a in assignments.values() if a.status == "rebooked" and a.itinerary for fid in a.itinerary.flight_ids
        )
        if not used:
            break
        fid = used.most_common(1)[0][0]
        sc.flights[fid].cancelled = True
        seats.free[fid] = 0
        _replan(sc, planner, plan, seats, assignments, _on_flight(assignments, fid))
    return assignments, planner

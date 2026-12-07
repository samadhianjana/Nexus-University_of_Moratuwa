"""Shared pieces for the comparison baselines.

Every baseline sees the same `Scenario`, applies the same hard constraints as the federated system
(interline permission, connection times, deadlines, curfews, overnight and assisted-travel rules,
refund requests) and is scored with the same metrics, so differences come from the method only.

Seats: the realistic central methods (FIFO, single agent, stale-data planner) get the seats airlines will sell,
`sellable_seats`, as the federated system does: no airline releases its private reserve. Only the oracle sees
every free seat (`free_seats`), as the upper bound.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Callable, Iterable

from ..agents.passenger import PassengerCoalitionAgent
from ..bus import EventBus
from ..data.generator import Scenario, disrupted_flights, original_carrier, recovery_start
from ..evaluation.metrics import compute_metrics
from ..graph import build_flight_graph, candidate_itineraries
from ..models import Assignment, Flight, Itinerary, PassengerGroup
from ..routing import MAX_CONNECTIONS, max_legs
from ..verifier import ConstraintVerifier

DEFAULT_TRANSFER_PRICE = 250.0


class Planner:
    """Candidate itineraries and scoring for one scenario, with the disrupted flight cancelled."""

    def __init__(self, sc: Scenario) -> None:
        self.sc = sc
        self.disrupted = sc.flights[sc.disrupted_flight]
        for fid in disrupted_flights(sc):  # one flight, or several in a hub-wide disruption
            sc.flights[fid].cancelled = True
        self.original = self.disrupted.carrier  # the main disrupted carrier (each group's own one is used below)
        self.not_before = recovery_start(sc)
        self.graph = build_flight_graph(sc.flights.values())
        self.verifier = ConstraintVerifier(sc.flights, sc.interline, sc.min_connection)
        self._bus = EventBus("baseline")  # the passenger rules are reused; nothing is published
        self._agents = {p: PassengerCoalitionAgent(g, self._bus, schedule=sc.flights) for p, g in sc.groups.items()}
        self.passengers_replanned = 0  # passengers whose plan was lost and had to be made again
        self.max_connections = MAX_CONNECTIONS  # the same system rule as the exchange: at most one stop
        # Public view (see with_passenger_confirmation): the planner does not read the passengers' private
        # preferences, so it may propose plans a passenger then rejects. `banned` holds those rejected plans.
        self.public = False
        self.banned: dict[str, set[tuple[str, ...]]] = defaultdict(set)
        self.passengers_rejected = 0  # passengers who rejected at least one proposed plan
        self.voucher_passengers = 0  # passengers who took an overnight plan for the standard voucher
        self.vouchers_paid = 0.0
        self.voucher_by_pnr: dict[str, float] = {}  # compensation per seat included in a group's price

    def carrier_of(self, pnr: str) -> str:
        """The carrier the group was booked with; its interline agreements decide the group's partners."""
        return original_carrier(self.sc, pnr) if pnr in self.sc.groups else self.original

    def price(self, flight: Flight) -> float:
        """Transfer price of one leg: the carrier's base price (a central planner knows it, no markup)."""
        return float(self.sc.airline_costs.get(flight.carrier, {}).get("base_transfer_price", DEFAULT_TRANSFER_PRICE))

    def connection_ok(self, a: Flight, b: Flight) -> bool:
        return b.dep - a.arr >= self.sc.min_connection.get(a.dest, 60)

    def options(self, group: PassengerGroup) -> list[Itinerary]:
        """Every itinerary this group could legally take, earliest arrival first."""
        out: list[Itinerary] = []
        agent = self._agents[group.pnr]
        legs_allowed = max_legs(self.max_connections)
        for legs in candidate_itineraries(self.graph, group.origin, group.dest, self.not_before, self.connection_ok, legs_allowed):
            it = Itinerary(
                group.pnr,
                [f.flight_id for f in legs],
                legs[-1].arr,
                [f.carrier for f in legs],
                sum(self.price(f) for f in legs),
            )
            if tuple(it.flight_ids) in self.banned[group.pnr]:
                continue
            if self.verifier.check_itinerary(group, it, self.carrier_of(group.pnr), self.not_before, set()):
                continue
            if not self.public and not agent.acceptable(it)[0]:
                continue
            out.append(it)
        return out

    def rebooked(self, group: PassengerGroup, it: Itinerary) -> Assignment:
        return Assignment(group.pnr, "rebooked", it, max(0, it.arrival - group.scheduled_arrival))

    def metrics(self, assignments: dict[str, Assignment]) -> dict:
        violations = self.verifier.audit(assignments, self.sc.groups)
        return compute_metrics(
            self.sc.groups, assignments, violations, messages=0, flights=self.sc.flights, min_connection=self.sc.min_connection
        )


# ---------------------------------------------------------------------------- public view of passengers

# What a central planner can read in a booking record: party size, route, the original flight and its arrival,
# assistance requests (SSR codes) and status tier. Deadlines, overnight tolerance, delay cost and whether the
# group would rather have a refund are private: only the passenger (or its agent) knows them.
STANDARD_VOUCHER = 150.0  # per passenger: the fixed overnight compensation a central airline offers
PRIVATE_FIELDS = {"deadline": None, "overnight_ok": True, "prefers_refund": False, "delay_cost_per_min": 1.0}
PassengerPlanFn = Callable[[Scenario, "Planner", dict[str, int], Iterable[str] | None], dict[str, Assignment]]


def public_scenario(sc: Scenario) -> Scenario:
    """The scenario as a central planner sees it: every group's private preferences replaced by neutral values."""
    groups = {p: dataclasses.replace(g, **PRIVATE_FIELDS) for p, g in sc.groups.items()}
    return dataclasses.replace(sc, groups=groups)


def with_passenger_confirmation(plan: PassengerPlanFn, contacts: int = 2) -> PassengerPlanFn:
    """Wrap a central plan function so it works from the public view and has its plans confirmed.

    The planner plans on `public_scenario(sc)`. Each proposed itinerary is then put to the passenger, who
    answers from their real preferences: a group that wanted a refund takes it (its seats go back), a group
    that rejects the itinerary (deadline, overnight, assisted connection) has it banned and is planned again
    on the seats left, up to `contacts` more times; after that it is stranded. Re-planned passengers count in
    `passengers_replanned`. This is the federated system's PASSENGER_BID / REJECT step, done after the fact.
    """

    def confirmed(sc: Scenario, planner: "Planner", free: dict[str, int], pnrs: Iterable[str] | None = None) -> dict[str, Assignment]:
        view = public_scenario(sc)
        planner.public = True
        left = dict(free)
        todo = sorted(sc.groups if pnrs is None else pnrs)
        out: dict[str, Assignment] = {}
        rejected_once: set[str] = set()
        for attempt in range(contacts + 1):
            proposed = plan(view, planner, left, todo)
            rejected: list[str] = []
            for pnr in sorted(proposed):
                a = proposed[pnr]
                g = sc.groups[pnr]
                if g.prefers_refund:  # learned only now, from the passenger
                    out[pnr] = Assignment(pnr, "refund", note="passenger chose refund when contacted")
                    continue
                if a.status != "rebooked":
                    out[pnr] = a
                    continue
                agent = planner._agents[pnr]
                ok, reason = agent.acceptable(a.itinerary)
                if not ok and g.deadline is not None and a.itinerary.arrival > g.deadline:
                    ok, reason = False, "deadline"
                if not ok:
                    # the airline's standard overnight voucher: taken only if it covers the group's private ask
                    ask = agent.voucher_ask(a.itinerary)
                    if ask is not None and ask <= STANDARD_VOUCHER * g.size:
                        a = dataclasses.replace(
                            a, itinerary=dataclasses.replace(a.itinerary, price=a.itinerary.price + STANDARD_VOUCHER)
                        )
                        planner.voucher_passengers += g.size
                        planner.voucher_by_pnr[pnr] = STANDARD_VOUCHER
                        planner.vouchers_paid += STANDARD_VOUCHER * g.size
                        ok = True
                if ok:
                    for f in a.itinerary.flight_ids:
                        left[f] = left.get(f, 0) - g.size
                    out[pnr] = a
                else:
                    planner.banned[pnr].add(tuple(a.itinerary.flight_ids))
                    rejected.append(pnr)
                    rejected_once.add(pnr)
                    out[pnr] = Assignment(pnr, "stranded", note=f"passenger rejected the proposed plan ({reason})")
            if not rejected or attempt == contacts:
                break
            planner.passengers_replanned += sum(sc.groups[p].size for p in rejected)
            todo = rejected
        planner.passengers_rejected += sum(sc.groups[p].size for p in rejected_once)
        planner.public = False
        return out

    return confirmed


def free_seats(sc: Scenario) -> dict[str, int]:
    """Every free seat, reserves included: what only the full-information oracle may use."""
    return {fid: f.seats_free for fid, f in sc.flights.items()}


def reserves(sc: Scenario) -> dict[str, int]:
    """Seats each airline keeps back on every flight (its private `reserve_seats`). Airlines withhold them from
    the exchange, so a realistic central planner cannot book them either."""
    return {fid: int(sc.airline_costs.get(f.carrier, {}).get("reserve_seats", 0)) for fid, f in sc.flights.items()}


def sellable_seats(sc: Scenario) -> dict[str, int]:
    """Free seats an airline will actually sell to someone else: free seats minus its reserve."""
    held_back = reserves(sc)
    return {fid: max(0, n - held_back[fid]) for fid, n in free_seats(sc).items()}

"""Shared pieces for the comparison baselines.

Every baseline sees the same `Scenario`, applies the same hard constraints as the federated system
(interline permission, connection times, deadlines, curfews, overnight and assisted-travel rules,
refund requests) and is scored with the same metrics, so differences come from the method only.

Seats: the realistic central methods (FIFO, single agent, stale-data planner) get the seats airlines will sell,
`sellable_seats`, as the federated system does: no airline releases its private reserve. Only the oracle sees
every free seat (`free_seats`), as the upper bound.
"""

from __future__ import annotations

from ..agents.passenger import PassengerCoalitionAgent
from ..bus import EventBus
from ..data.generator import Scenario
from ..evaluation.metrics import compute_metrics
from ..graph import build_flight_graph, candidate_itineraries
from ..models import Assignment, Flight, Itinerary, PassengerGroup
from ..verifier import ConstraintVerifier

DEFAULT_TRANSFER_PRICE = 250.0


class Planner:
    """Candidate itineraries and scoring for one scenario, with the disrupted flight cancelled."""

    def __init__(self, sc: Scenario) -> None:
        self.sc = sc
        self.disrupted = sc.flights[sc.disrupted_flight]
        self.disrupted.cancelled = True
        self.original = self.disrupted.carrier
        self.not_before = self.disrupted.dep
        self.graph = build_flight_graph(sc.flights.values())
        self.verifier = ConstraintVerifier(sc.flights, sc.interline, sc.min_connection)
        self._bus = EventBus("baseline")  # the passenger rules are reused; nothing is published
        self._agents = {p: PassengerCoalitionAgent(g, self._bus, schedule=sc.flights) for p, g in sc.groups.items()}
        self.passengers_replanned = 0  # passengers whose plan was lost and had to be made again

    def price(self, flight: Flight) -> float:
        """Transfer price of one leg: the carrier's base price (a central planner knows it, no markup)."""
        return float(self.sc.airline_costs.get(flight.carrier, {}).get("base_transfer_price", DEFAULT_TRANSFER_PRICE))

    def connection_ok(self, a: Flight, b: Flight) -> bool:
        return b.dep - a.arr >= self.sc.min_connection.get(a.dest, 60)

    def options(self, group: PassengerGroup) -> list[Itinerary]:
        """Every itinerary this group could legally take, earliest arrival first."""
        out: list[Itinerary] = []
        agent = self._agents[group.pnr]
        for legs in candidate_itineraries(self.graph, group.origin, group.dest, self.not_before, self.connection_ok):
            it = Itinerary(
                group.pnr,
                [f.flight_id for f in legs],
                legs[-1].arr,
                [f.carrier for f in legs],
                sum(self.price(f) for f in legs),
            )
            if self.verifier.check_itinerary(group, it, self.original, self.not_before, set()):
                continue
            if not agent.acceptable(it)[0]:
                continue
            out.append(it)
        return out

    def rebooked(self, group: PassengerGroup, it: Itinerary) -> Assignment:
        return Assignment(group.pnr, "rebooked", it, max(0, it.arrival - group.scheduled_arrival))

    def metrics(self, assignments: dict[str, Assignment]) -> dict:
        violations = self.verifier.audit(assignments, self.sc.groups)
        return compute_metrics(self.sc.groups, assignments, violations, messages=0, flights=self.sc.flights)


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

"""Constraint and Safety Verifier: a deterministic rule checker.

Feasibility is decided here and never by an LLM.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .models import Assignment, Flight, Itinerary, PassengerGroup


@dataclass
class Violation:
    rule: str
    detail: str


class ConstraintVerifier:
    def __init__(
        self,
        flights: dict[str, Flight],
        interline: dict[tuple[str, str], str],
        mct: dict[str, int],
        default_mct: int = 60,
    ) -> None:
        self.flights = flights
        self.interline = interline
        self.mct = mct
        self.default_mct = default_mct

    def check_itinerary(
        self, group: PassengerGroup, it: Itinerary, original_carrier: str, not_before: int, committed: set[str]
    ) -> list[Violation]:
        v: list[Violation] = []
        if group.pnr in committed:
            v.append(Violation("one_itinerary_per_passenger", f"{group.pnr} already committed"))
        legs = [self.flights.get(fid) for fid in it.flight_ids]
        if any(f is None for f in legs):
            return v + [Violation("unknown_flight", str(it.flight_ids))]
        for f in legs:
            if f.cancelled:
                v.append(Violation("cancelled_flight", f.flight_id))
            if f.carrier != original_carrier and self.interline.get((original_carrier, f.carrier), "none") == "none":
                v.append(Violation("interline_permission", f"{original_carrier}->{f.carrier}"))
        if legs[0].dep < not_before:
            v.append(Violation("departed_flight", legs[0].flight_id))
        for a, b in zip(legs, legs[1:]):
            if b.dep - a.arr < self.mct.get(a.dest, self.default_mct):
                v.append(Violation("min_connection_time", f"{a.flight_id}->{b.flight_id}"))
        if group.deadline is not None and it.arrival > group.deadline:
            v.append(Violation("deadline", f"{group.pnr} arrives {it.arrival} > {group.deadline}"))
        return v

    def audit(self, assignments: dict[str, Assignment], groups: dict[str, PassengerGroup]) -> list[Violation]:
        """Whole-plan audit after a run: capacity and one itinerary per passenger."""
        v: list[Violation] = []
        used: dict[str, int] = defaultdict(int)
        for a in assignments.values():
            if a.status == "rebooked" and a.itinerary:
                for fid in a.itinerary.flight_ids:
                    used[fid] += groups[a.pnr].size
        for fid, seats in used.items():
            f = self.flights[fid]
            if seats > f.capacity - f.booked:
                v.append(Violation("capacity", f"{fid}: {seats} assigned > {f.capacity - f.booked} free"))
            if f.cancelled:
                v.append(Violation("cancelled_flight", fid))
        return v

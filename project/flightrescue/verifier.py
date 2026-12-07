"""Constraint and Safety Verifier: a deterministic rule checker.

Feasibility is decided here and never by an LLM.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .models import Assignment, Flight, Itinerary, PassengerGroup
from .routing import MAX_CONNECTIONS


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
        curfews: dict[str, tuple[int, int]] | None = None,
        accessibility_buffer: int = 30,
    ) -> None:
        self.flights = flights
        self.interline = interline
        self.mct = mct
        self.default_mct = default_mct
        # airport -> (start_min, end_min) of the quiet period. Shared with the airport agent
        # (pass its dict), so a curfew set there is enforced here. start > end wraps midnight.
        self.curfews = curfews if curfews is not None else {}
        self.accessibility_buffer = accessibility_buffer  # extra minutes an assisted transfer needs

    def _in_curfew(self, airport: str, minute: int) -> bool:
        window = self.curfews.get(airport)
        if window is None:
            return False
        start, end = window
        t = minute % (24 * 60)
        return start <= t < end if start <= end else (t >= start or t < end)

    def check_itinerary(
        self, group: PassengerGroup, it: Itinerary, original_carrier: str, not_before: int, committed: set[str]
    ) -> list[Violation]:
        v: list[Violation] = []
        if group.pnr in committed:
            v.append(Violation("one_itinerary_per_passenger", f"{group.pnr} already committed"))
        legs = [self.flights.get(fid) for fid in it.flight_ids]
        if any(f is None for f in legs):
            return v + [Violation("unknown_flight", str(it.flight_ids))]
        if len(legs) - 1 > MAX_CONNECTIONS:
            v.append(Violation("max_connections", f"{group.pnr}: {len(legs) - 1} changes of plane > {MAX_CONNECTIONS}"))
        for f in legs:
            if f.cancelled:
                v.append(Violation("cancelled_flight", f.flight_id))
            if f.carrier != original_carrier and self.interline.get((original_carrier, f.carrier), "none") == "none":
                v.append(Violation("interline_permission", f"{original_carrier}->{f.carrier}"))
        if legs[0].dep < not_before:
            v.append(Violation("departed_flight", legs[0].flight_id))
        for f in legs:
            if self._in_curfew(f.origin, f.dep):
                v.append(Violation("airport_curfew", f"{f.flight_id} departs {f.origin} during curfew"))
            if self._in_curfew(f.dest, f.arr):
                v.append(Violation("airport_curfew", f"{f.flight_id} arrives {f.dest} during curfew"))
        for a, b in zip(legs, legs[1:]):
            gap = b.dep - a.arr
            mct = self.mct.get(a.dest, self.default_mct)
            if gap < mct:
                v.append(Violation("min_connection_time", f"{a.flight_id}->{b.flight_id}"))
            elif group.accessibility and gap < mct + self.accessibility_buffer:
                v.append(
                    Violation("accessibility_connection", f"{group.pnr} needs {mct + self.accessibility_buffer} min at {a.dest}")
                )
        if group.deadline is not None and it.arrival > group.deadline:
            v.append(Violation("deadline", f"{group.pnr} arrives {it.arrival} > {group.deadline}"))
        return v

    def audit(self, assignments: dict[str, Assignment], groups: dict[str, PassengerGroup]) -> list[Violation]:
        """Whole-plan audit after a run: capacity and one itinerary per passenger."""
        v: list[Violation] = []
        used: dict[str, int] = defaultdict(int)
        for a in assignments.values():
            if a.status == "rebooked" and a.itinerary:
                for it, n in a.pieces(groups[a.pnr].size):  # a split group uses each part's seats
                    for fid in it.flight_ids:
                        used[fid] += n
        for fid, seats in used.items():
            f = self.flights[fid]
            if seats > f.capacity - f.booked:
                v.append(Violation("capacity", f"{fid}: {seats} assigned > {f.capacity - f.booked} free"))
            if f.cancelled:
                v.append(Violation("cancelled_flight", fid))
        return v

"""Airport and Connection Agent: owns minimum connection times, curfews, closures and
slot restrictions (all synthetic).

`curfews` is the same dict object the verifier reads, so a curfew set here is also
enforced there. The coordinator asks `connection_ok` while it builds candidate
itineraries, so a bad connection is dropped before any seats are held.
"""

from __future__ import annotations

from ..bus import EventBus
from ..models import Flight
from .base import Agent

DAY = 24 * 60


class AirportConnectionAgent(Agent):
    def __init__(self, bus: EventBus, min_connection: dict[str, int], default_mct: int = 60) -> None:
        super().__init__("airport", bus)
        self._mct = dict(min_connection)
        self._default_mct = default_mct
        self.closed_airports: set[str] = set()
        self.curfews: dict[str, tuple[int, int]] = {}  # airport -> (start_min, end_min); start > end wraps midnight
        # airport -> hours of the day (0-23) with no spare departure slots or gates for extra transfers
        self.slot_restrictions: dict[str, set[int]] = {}

    # ------------------------------------------------------------------ settings

    def close_airport(self, airport: str) -> None:
        self.closed_airports.add(airport)

    def reopen_airport(self, airport: str) -> None:
        self.closed_airports.discard(airport)

    def set_curfew(self, airport: str, start_min: int, end_min: int) -> None:
        self.curfews[airport] = (start_min % DAY, end_min % DAY)  # mutate in place: shared with the verifier

    def restrict_slots(self, airport: str, hours: set[int] | list[int]) -> None:
        self.slot_restrictions.setdefault(airport, set()).update(h % 24 for h in hours)

    # ------------------------------------------------------------------ checks

    def mct(self, airport: str) -> int:
        return self._mct.get(airport, self._default_mct)

    def in_curfew(self, airport: str, minute: int) -> bool:
        window = self.curfews.get(airport)
        if window is None:
            return False
        start, end = window
        t = minute % DAY
        return start <= t < end if start <= end else (t >= start or t < end)

    def slot_blocked(self, airport: str, minute: int) -> bool:
        return (minute % DAY) // 60 in self.slot_restrictions.get(airport, set())

    def flight_ok(self, f: Flight) -> tuple[bool, str]:
        """Can this flight be used for a rebooking at all (closures, curfews)?"""
        for airport in (f.origin, f.dest):
            if airport in self.closed_airports:
                return False, f"{airport} closed"
        if self.in_curfew(f.origin, f.dep):
            return False, f"{f.flight_id} departs {f.origin} during curfew"
        if self.in_curfew(f.dest, f.arr):
            return False, f"{f.flight_id} arrives {f.dest} during curfew"
        return True, ""

    def connection_ok(self, inbound: Flight, outbound: Flight) -> bool:
        """Valid if both legs may fly, the hub has a free slot for the transfer departure, and
        the next departure minus the arrival is at least the minimum connection time."""
        if inbound.dest != outbound.origin:
            return False
        if not (self.flight_ok(inbound)[0] and self.flight_ok(outbound)[0]):
            return False
        if self.slot_blocked(outbound.origin, outbound.dep):
            return False
        return outbound.dep - inbound.arr >= self.mct(inbound.dest)

    def itinerary_ok(self, legs: list[Flight]) -> tuple[bool, str]:
        """Full check of an itinerary, direct flights included. Returns (ok, reason)."""
        if not legs:
            return False, "empty itinerary"
        for f in legs:
            ok, reason = self.flight_ok(f)
            if not ok:
                return False, reason
        for a, b in zip(legs, legs[1:]):
            if a.dest != b.origin:
                return False, f"{a.flight_id} does not connect to {b.flight_id}"
            if self.slot_blocked(b.origin, b.dep):
                return False, f"no transfer slot at {b.origin} for {b.flight_id}"
            if b.dep - a.arr < self.mct(a.dest):
                return False, f"{a.flight_id}->{b.flight_id} under the {self.mct(a.dest)} min connection time"
        return True, ""

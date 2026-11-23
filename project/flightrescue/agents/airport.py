"""Airport and Connection Agent: owns minimum connection times, curfews and closures (synthetic)."""

from __future__ import annotations

from ..bus import EventBus
from ..models import Flight
from .base import Agent


class AirportConnectionAgent(Agent):
    def __init__(self, bus: EventBus, min_connection: dict[str, int], default_mct: int = 60) -> None:
        super().__init__("airport", bus)
        self._mct = dict(min_connection)
        self._default_mct = default_mct
        self.closed_airports: set[str] = set()
        self.curfews: dict[str, tuple[int, int]] = {}  # airport -> (start_min, end_min); TODO: enforce

    def mct(self, airport: str) -> int:
        return self._mct.get(airport, self._default_mct)

    def connection_ok(self, inbound: Flight, outbound: Flight) -> bool:
        """Valid if next departure minus current arrival is at least the minimum connection time."""
        if inbound.dest != outbound.origin or inbound.dest in self.closed_airports:
            return False
        return outbound.dep - inbound.arr >= self.mct(inbound.dest)

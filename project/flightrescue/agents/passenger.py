"""Passenger Coalition Agent: one per PNR or travelling group.

Scores offers by passenger benefit rather than airline profit, and rejects offers
that break its own constraints.
"""

from __future__ import annotations

from ..bus import EventBus
from ..messages import MessageType
from ..models import Itinerary, PassengerGroup
from .base import Agent

OVERNIGHT_CUTOFF = 24 * 60


class PassengerCoalitionAgent(Agent):
    def __init__(self, group: PassengerGroup, bus: EventBus) -> None:
        super().__init__(f"passenger:{group.pnr}", bus)
        self.group = group  # private: only this agent sees the full preference profile

    def acceptable(self, it: Itinerary) -> tuple[bool, str]:
        g = self.group
        if g.deadline is not None and it.arrival > g.deadline:
            return False, "misses hard arrival deadline"
        if not g.overnight_ok and it.arrival >= OVERNIGHT_CUTOFF:
            return False, "overnight not acceptable"
        # TODO: accessibility check against airport/aircraft assistance capability
        return True, ""

    def utility(self, it: Itinerary) -> float:
        """Higher is better. Passenger-side view: delay and connections hurt, price does not."""
        delay = max(0, it.arrival - self.group.scheduled_arrival)
        return -(delay * self.group.delay_cost_per_min) - 30.0 * (len(it.flight_ids) - 1)

    def bid(self, candidates: list[Itinerary]) -> list[Itinerary]:
        """Return acceptable itineraries in preference order and publish PASSENGER_BID or REJECT."""
        if self.group.prefers_refund:
            self.send(MessageType.REJECT, {"pnr": self.group.pnr, "reason": "prefers refund"}, "coordinator")
            return []
        ranked = []
        for it in candidates:
            ok, _ = self.acceptable(it)
            if ok:
                ranked.append(it)
        ranked.sort(key=self.utility, reverse=True)
        if ranked:
            self.send(
                MessageType.PASSENGER_BID,
                {"pnr": self.group.pnr, "size": self.group.size, "preferred": [i.flight_ids for i in ranked[:3]]},
                "coordinator",
            )
        else:
            self.send(MessageType.REJECT, {"pnr": self.group.pnr, "reason": "no acceptable offer"}, "coordinator")
        return ranked

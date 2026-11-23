"""Airline Inventory Agent: one per carrier.

Owns its seat inventory, cost model and commercial rules, and reveals only partial
seat offers (flight, quantity, transfer price, hold time, version).
"""

from __future__ import annotations

import itertools

from ..bus import EventBus
from ..holds import HoldStore
from ..messages import MessageType
from ..models import Flight, Offer
from .base import Agent

_offer_ids = itertools.count(1)


class AirlineInventoryAgent(Agent):
    def __init__(
        self,
        carrier: str,
        bus: EventBus,
        flights: dict[str, Flight],
        holds: HoldStore,
        costs: dict,
        hold_ttl: float,
    ) -> None:
        super().__init__(f"airline:{carrier}", bus)
        self.carrier = carrier
        self._flights = {fid: f for fid, f in flights.items() if f.carrier == carrier}  # private
        self._holds = holds
        self._costs = costs  # private economics, never published
        self._hold_ttl = hold_ttl
        self._version = 0

    def owns(self, flight_id: str) -> bool:
        return flight_id in self._flights

    def respond_to_call(self, demand: dict[str, int]) -> list[Offer]:
        """Answer a CALL_FOR_CAPACITY with partial offers for this carrier's flights.

        `demand` maps flight_id -> seats requested.

        TODO: replace the greedy rule with a local OR-Tools CP-SAT / min-cost-flow model that
        decides which requests to accept and at what simulated transfer price.
        """
        if self.failed:
            return []
        self._version += 1
        offers: list[Offer] = []
        reserve = self._costs.get("reserve_seats", 0)
        base_price = self._costs.get("base_transfer_price", 250.0)
        for flight_id, wanted in demand.items():
            f = self._flights.get(flight_id)
            if f is None or f.cancelled:
                continue
            free = self._holds.free_seats(flight_id) - reserve
            if free <= 0:
                continue
            seats = min(free, wanted)
            scarcity = 1.0 + max(0.0, 1.0 - free / max(1, f.capacity)) * 0.5
            offer = Offer(
                offer_id=f"OF{next(_offer_ids):06d}",
                carrier=self.carrier,
                flight_id=flight_id,
                seats=seats,
                transfer_price=round(base_price * scarcity, 2),
                hold_seconds=self._hold_ttl,
                version=self._version,
            )
            offers.append(offer)
            self.send(MessageType.AIRLINE_OFFER, offer.to_dict(), recipient="coordinator")
        return offers

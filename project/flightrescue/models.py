"""Core domain objects. Times are minutes from midnight of the simulated operating day."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Flight:
    flight_id: str
    carrier: str
    origin: str
    dest: str
    dep: int
    arr: int
    capacity: int
    booked: int
    cancelled: bool = False

    @property
    def seats_free(self) -> int:
        return 0 if self.cancelled else max(0, self.capacity - self.booked)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PassengerGroup:
    """One PNR or travelling group. All attributes are synthetic."""

    pnr: str
    size: int
    origin: str
    dest: str
    original_flight: str
    scheduled_arrival: int
    deadline: int | None = None  # latest acceptable arrival
    accessibility: bool = False  # e.g. wheelchair assistance
    keep_together: bool = True
    overnight_ok: bool = True
    prefers_refund: bool = False
    delay_cost_per_min: float = 1.0
    priority_class: str = "standard"
    max_connections: int = 1  # changes of plane the passenger accepts: 0 = direct flights only

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Offer:
    """A partial seat offer revealed by an airline agent (never its full inventory)."""

    offer_id: str
    carrier: str
    flight_id: str
    seats: int
    transfer_price: float
    hold_seconds: float
    version: int = 1
    # Most of `seats` that may go to other carriers' passengers (the airline's private partner policy decides).
    # None: any group may use every seat offered (an airline that accepts partner passengers freely).
    partner_seats: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Itinerary:
    pnr: str
    flight_ids: list[str]
    arrival: int
    carriers: list[str] = field(default_factory=list)
    price: float = 0.0
    tight_connections: int = 0  # changes of plane within routing.TIGHT_MARGIN_MINUTES of the hub's minimum

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Assignment:
    """Outcome for one passenger group after recovery."""

    pnr: str
    status: str  # "rebooked" | "refund" | "stranded" | "pending_approval" | "waitlisted"
    itinerary: Itinerary | None = None
    delay_minutes: int = 0
    note: str = ""
    # A group split across itineraries (with its consent and the controller's approval): one entry per part,
    # {"size": passengers, "itinerary": Itinerary}. Empty for the usual whole-group plan; `itinerary` is then
    # the plan, and for a split it is the first part's.
    parts: list[dict] = field(default_factory=list)

    def pieces(self, group_size: int) -> list[tuple[Itinerary, int]]:
        """(itinerary, passengers) for every part of the plan: the whole group on `itinerary`, or each split part."""
        if self.parts:
            return [(p["itinerary"], int(p["size"])) for p in self.parts]
        return [(self.itinerary, group_size)] if self.itinerary else []

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

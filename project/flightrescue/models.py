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

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Itinerary:
    pnr: str
    flight_ids: list[str]
    arrival: int
    carriers: list[str] = field(default_factory=list)
    price: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Assignment:
    """Outcome for one passenger group after recovery."""

    pnr: str
    status: str  # "rebooked" | "refund" | "stranded" | "pending_approval"
    itinerary: Itinerary | None = None
    delay_minutes: int = 0
    note: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

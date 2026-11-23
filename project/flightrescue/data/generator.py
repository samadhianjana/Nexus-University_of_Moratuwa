"""Deterministic synthetic scenario generator.

Seat inventory, airline economics, interline agreements, accessibility flags and all PNRs
are generated here from a random seed and are disclosed as simulated.

TODO: replace the toy network with a slice built from BTS data (see loaders.py) and draw
passenger attributes from distributions learned from the BTS O&D Survey.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..models import Flight, PassengerGroup

CARRIERS = ["AA", "UA", "WN"]
# Interline agreement graph: (from_carrier, to_carrier) -> "full" | "economy" | "none"
DEFAULT_INTERLINE = {
    ("AA", "UA"): "economy",
    ("UA", "AA"): "economy",
    ("AA", "WN"): "none",
    ("WN", "AA"): "none",
    ("UA", "WN"): "full",
    ("WN", "UA"): "full",
}
MIN_CONNECTION_MINUTES = {"ORD": 50, "DEN": 45, "LAS": 40, "SFO": 60}


@dataclass
class Scenario:
    seed: int
    flights: dict[str, Flight]
    groups: dict[str, PassengerGroup]
    disrupted_flight: str
    interline: dict[tuple[str, str], str] = field(default_factory=lambda: dict(DEFAULT_INTERLINE))
    min_connection: dict[str, int] = field(default_factory=lambda: dict(MIN_CONNECTION_MINUTES))
    # Private airline economics, keyed by carrier. Only the airline agent reads its own entry.
    airline_costs: dict[str, dict] = field(default_factory=dict)


def _flight(fid, carrier, o, d, dep, dur, cap, load, rng) -> Flight:
    return Flight(fid, carrier, o, d, dep, dep + dur, cap, min(cap, int(cap * load + rng.randint(-5, 5))))


def generate_scenario(seed: int = 42, n_passengers: int = 90, high_load: bool = False) -> Scenario:
    rng = random.Random(seed)
    load = 0.95 if high_load else 0.82
    flights: list[Flight] = []

    # The disrupted flight: ORD -> SFO at 08:00
    disrupted = Flight("AA100", "AA", "ORD", "SFO", 8 * 60, 8 * 60 + 270, 180, 180)
    flights.append(disrupted)

    # Direct alternatives across the day
    n = 0
    for carrier in CARRIERS:
        for dep_h in (9, 12, 15, 18, 21):
            n += 1
            flights.append(_flight(f"{carrier}{200 + n}", carrier, "ORD", "SFO", dep_h * 60 + rng.randint(0, 50), 270, 180, load, rng))
    # One-stop alternatives via DEN and LAS
    for carrier in CARRIERS:
        for hub, d1, d2 in (("DEN", 150, 150), ("LAS", 210, 90)):
            for dep_h in (9, 13, 17):
                n += 1
                dep = dep_h * 60 + rng.randint(0, 40)
                f1 = _flight(f"{carrier}{300 + n}", carrier, "ORD", hub, dep, d1, 160, load, rng)
                n += 1
                f2 = _flight(f"{carrier}{300 + n}", carrier, hub, "SFO", f1.arr + rng.randint(55, 120), d2, 160, load, rng)
                flights += [f1, f2]

    # Synthetic passenger groups from the disrupted flight
    groups: dict[str, PassengerGroup] = {}
    remaining = n_passengers
    i = 0
    while remaining > 0:
        i += 1
        size = min(remaining, rng.choices([1, 2, 3, 4], weights=[60, 25, 8, 7])[0])
        if i == 1 and remaining >= 5:
            size = 5  # the demo family of five
        remaining -= size
        groups[f"PNR{i:04d}"] = PassengerGroup(
            pnr=f"PNR{i:04d}",
            size=size,
            origin="ORD",
            dest="SFO",
            original_flight=disrupted.flight_id,
            scheduled_arrival=disrupted.arr,
            deadline=disrupted.arr + rng.choice([180, 360, 600]) if rng.random() < 0.15 else None,
            accessibility=rng.random() < 0.02,
            keep_together=size > 1 and rng.random() < 0.8,
            overnight_ok=rng.random() < 0.6,
            prefers_refund=rng.random() < 0.05,
            delay_cost_per_min=round(rng.uniform(0.5, 3.0), 2),
            priority_class=rng.choices(["standard", "elite"], weights=[85, 15])[0],
        )

    airline_costs = {c: {"base_transfer_price": rng.uniform(150, 350), "reserve_seats": rng.randint(0, 4)} for c in CARRIERS}
    return Scenario(
        seed=seed,
        flights={f.flight_id: f for f in flights},
        groups=groups,
        disrupted_flight=disrupted.flight_id,
        airline_costs=airline_costs,
    )

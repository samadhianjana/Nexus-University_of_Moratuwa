"""Direct and transit alternatives.

The exchange offers both kinds of alternative:

* direct: one flight from the passenger's origin to their destination;
* transit: two flights with one change of plane at a hub (never more than one stop).

Every connection must meet the hub's minimum connection time (the airport agent's rule, re-checked by the
verifier). A connection within TIGHT_MARGIN_MINUTES of that minimum is marked "tight": legal, but a late
inbound flight could break it. Passengers and controllers see which kind each alternative is, where it stops
and how long the change of plane is.
"""

from __future__ import annotations

from typing import Callable

from .models import Flight

DIRECT = "direct"
TRANSIT = "transit"
TIGHT_MARGIN_MINUTES = 30  # a connection this close to the minimum connection time is "tight"
LONG_WAIT_MINUTES = 240  # a wait at the hub longer than this is labelled "long wait"
ROUTING_POLICIES = ("both", "direct")  # ProtocolConfig.routing


def max_legs(policy: str) -> int:
    """Flights per itinerary under a routing policy: 1 for direct only, 2 (one stop) for both."""
    if policy not in ROUTING_POLICIES:
        raise ValueError(f"unknown routing policy {policy!r}; use one of {ROUTING_POLICIES}")
    return 1 if policy == "direct" else 2


def route_profile(
    flight_ids: list[str], flights: dict[str, Flight], mct: Callable[[str], int] | None = None
) -> dict:
    """Describe an itinerary: direct or transit, the stops, each connection's length and whether any is tight.

    `mct` gives the minimum connection time at an airport; without it no connection is marked tight.
    """
    legs = [flights.get(fid) for fid in flight_ids]
    kind = DIRECT if len(flight_ids) <= 1 else TRANSIT
    if any(f is None for f in legs):
        return {"type": kind, "stops": max(0, len(flight_ids) - 1), "via": [], "connection_minutes": [], "tight_connection": False, "long_wait": False}
    gaps = [b.dep - a.arr for a, b in zip(legs, legs[1:])]
    tight = mct is not None and any(gap < mct(a.dest) + TIGHT_MARGIN_MINUTES for gap, a in zip(gaps, legs))
    return {
        "type": kind,
        "stops": len(legs) - 1,
        "via": [a.dest for a in legs[:-1]],
        "connection_minutes": gaps,
        "tight_connection": tight,
        "long_wait": any(gap > LONG_WAIT_MINUTES for gap in gaps),
    }

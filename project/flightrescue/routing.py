"""Direct and transit alternatives.

The exchange offers both kinds of alternative:

* direct: one flight from the passenger's origin to their destination;
* transit: two flights with one change of plane at a hub (never more than one stop: MAX_CONNECTIONS, a system
  rule the verifier enforces). ProtocolConfig.max_connections = 0 offers direct flights only, and a passenger
  can ask for direct flights only (PassengerGroup.max_connections = 0).

Direct is preferred: each connection costs the passenger agent CONNECTION_PENALTY minutes of utility and J(R)
connection_risk, so a one-stop itinerary wins only when it arrives clearly earlier or no direct seat is left.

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
MAX_CONNECTIONS = 1  # system rule: never more than one change of plane


def max_legs(max_connections: int) -> int:
    """Flights per itinerary when at most `max_connections` changes of plane are allowed (0 or 1)."""
    if not 0 <= max_connections <= MAX_CONNECTIONS:
        raise ValueError(f"max_connections must be 0 or {MAX_CONNECTIONS}, not {max_connections!r}")
    return max_connections + 1


def route_label(flight_ids: list[str], flights: dict[str, Flight]) -> str:
    """"direct" or "1 stop via DEN": how PROVISIONAL_MATCH and COMMIT messages describe a plan."""
    if len(flight_ids) <= 1:
        return DIRECT
    stops = [flights[f].dest if f in flights else "?" for f in flight_ids[:-1]]
    return f"{len(stops)} stop via " + ", ".join(stops)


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

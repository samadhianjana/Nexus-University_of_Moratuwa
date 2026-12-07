"""How the portal shows the exchange's simulated flights to a passenger.

The simulation uses carrier codes (AA, UA, WN). On the Nexus Air site they appear as fictional
airlines, so the demo never presents itself as a real carrier. The exchange's own flight id is
kept in every view as `ref`, so a flight on the portal can be found in the dashboard's event log.
"""

from __future__ import annotations

# simulation carrier -> (display code, display name); the first is the passenger's own airline
CARRIERS: dict[str, tuple[str, str]] = {
    "AA": ("NX", "Nexus Air"),
    "UA": ("SK", "Skyline Airways"),
    "WN": ("CR", "Coral Air"),
}

CITIES: dict[str, str] = {
    "ORD": "Chicago",
    "SFO": "San Francisco",
    "DEN": "Denver",
    "LAS": "Las Vegas",
    "LAX": "Los Angeles",
    "SEA": "Seattle",
    "PHX": "Phoenix",
    "DFW": "Dallas",
    "IAH": "Houston",
    "ATL": "Atlanta",
    "JFK": "New York",
    "MSP": "Minneapolis",
    "SLC": "Salt Lake City",
}


def carrier(code: str) -> tuple[str, str]:
    return CARRIERS.get(code, (code, f"Partner airline {code}"))


def flight_number(flight_id: str, carrier_code: str) -> str:
    """AA201 -> NX201: the display code replaces the simulation's carrier prefix."""
    display, _ = carrier(carrier_code)
    return display + flight_id[len(carrier_code):] if flight_id.startswith(carrier_code) else flight_id


def city(code: str) -> str:
    return CITIES.get(code, code)


def leg_view(leg: dict) -> dict:
    code, name = carrier(leg.get("carrier", ""))
    return {
        "flight": flight_number(leg["flight_id"], leg.get("carrier", "")),
        "ref": leg["flight_id"],
        "airline": name,
        "airline_code": code,
        "partner": code != "NX",
        "from": leg.get("origin"),
        "from_city": city(leg.get("origin", "")),
        "to": leg.get("dest"),
        "to_city": city(leg.get("dest", "")),
        "departs": leg.get("dep_time"),
        "arrives": leg.get("arr_time"),
        "cancelled": leg.get("cancelled", False),
    }


def _duration(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def route_short(route: dict | None, connections: int = 0) -> str:
    """"Direct" or "1 stop via Denver"."""
    if not route or route.get("type") == "direct" or not route.get("via"):
        return "Direct" if not connections else f"{connections} stop{'s' if connections > 1 else ''}"
    return f"{route['stops']} stop via " + " and ".join(city(v) for v in route["via"])


def route_text(route: dict | None, connections: int = 0) -> str:
    """"Direct", or "1 stop via Denver · 1 h 05 min to change planes" (with a warning when the change is tight)."""
    text = route_short(route, connections)
    if not route or route.get("type") == "direct" or not route.get("via"):
        return text
    if route.get("connection_minutes"):
        text += f" · {_duration(min(route['connection_minutes']))} to change planes"
    if route.get("tight_connection"):
        text += " (tight connection)"
    if route.get("long_wait"):
        text += " (long wait)"
    return text


def itinerary_view(it: dict | None) -> dict | None:
    """A passenger's view of an itinerary: no prices (rebooking after a cancellation is free to them)."""
    if not it:
        return None
    legs = [leg_view(leg) for leg in it["legs"]]
    route = it.get("route")
    return {
        "legs": legs,
        "refs": it["flight_ids"],
        "arrives": it["arrival_time"],
        "connections": it["connections"],
        "direct": it["connections"] == 0,
        "route": route_short(route, it["connections"]),
        "route_text": route_text(route, it["connections"]),
        "tight_connection": bool(route and route.get("tight_connection")),
        "summary": " + ".join(leg["flight"] for leg in legs),
    }


STATUS_TEXT = {
    "rebooked": "Confirmed on a new flight",
    "pending_approval": "New flight held, awaiting a quick check by our operations team",
    "refund": "Refund requested",
    "stranded": "No suitable flight found yet",
    "waitlisted": "On the waitlist: we will rebook you as soon as flights resume, or take a refund now",
}


def booking_view(b: dict) -> dict:
    a = b.get("assignment") or {}
    it = itinerary_view(a.get("itinerary"))
    return {
        "pnr": b["pnr"],
        "passengers": b["passengers"],
        "from": b["origin"],
        "from_city": city(b["origin"]),
        "to": b["dest"],
        "to_city": city(b["dest"]),
        "original": leg_view(b["original_flight"]),
        "scheduled_arrival": b["scheduled_arrival_time"],
        "status": a.get("status", "waiting"),
        "status_text": STATUS_TEXT.get(a.get("status", ""), "We are working on your new plan"),
        "delay_minutes": a.get("delay_minutes", 0),
        "itinerary": it,
        "split": [{"passengers": p["size"], "itinerary": itinerary_view(p["itinerary"])} for p in a.get("parts", [])],
        "preferences": {
            "arrive_by": b["preferences"]["deadline_time"],
            "wheelchair_assistance": b["preferences"]["accessibility"],
            "keep_group_together": b["preferences"]["keep_together"],
            "overnight_ok": b["preferences"]["overnight_ok"],
            "direct_only": b["preferences"].get("max_connections", 1) == 0,
        },
    }


def option_view(option_id: str, o: dict) -> dict:
    view = itinerary_view(o)
    view["option_id"] = option_id
    view["delay_minutes"] = o.get("delay_minutes", 0)
    view["needs_check"] = bool(o.get("needs_approval"))
    return view

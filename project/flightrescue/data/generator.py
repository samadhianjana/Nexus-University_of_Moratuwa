"""Deterministic synthetic scenario generator.

Seat inventory, airline economics, interline agreements, accessibility flags and all PNRs
are generated here from a random seed and are disclosed as simulated.

Two sources:
* synthetic (default): a toy ORD-SFO network, fully made up;
* bts: one operating day of real BTS On-Time Performance flights for a route (nonstop and one-stop options
  through the busiest hubs), with party sizes and transfer prices drawn from the BTS O&D Survey when it is
  available. Seat inventory, loads, passenger attributes and interline agreements are still synthetic.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

import pandas as pd

from ..config import BTS_DATE, BTS_PATH, DB1B_PATH
from ..models import Flight, PassengerGroup
from . import loaders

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
MAX_DETOUR = 1.3  # one-stop routes may be at most this much longer than the nonstop distance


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
    # Where the scenario came from (source, date, route, carriers...). Informational only.
    meta: dict = field(default_factory=dict)
    # Hub-wide disruption: more flights cancelled at the same time as `disrupted_flight`, usually of other
    # carriers, each with its own passengers (see add_hub_disruption). Empty for a single cancellation.
    extra_disrupted: list[str] = field(default_factory=list)


def disrupted_flights(sc: Scenario) -> list[str]:
    """Every flight cancelled by the initial disruption: `disrupted_flight` first, then `extra_disrupted`."""
    return [sc.disrupted_flight, *sc.extra_disrupted]


def recovery_start(sc: Scenario) -> int:
    """The time the disruption is announced and recovery starts: the earliest cancelled departure."""
    return min(sc.flights[f].dep for f in disrupted_flights(sc))


def original_carrier(sc: Scenario, pnr: str) -> str:
    """The carrier a group was booked with: it decides which interline agreements apply to the group."""
    return sc.flights[sc.groups[pnr].original_flight].carrier


def _flight(fid, carrier, o, d, dep, dur, cap, load, rng) -> Flight:
    return Flight(fid, carrier, o, d, dep, dep + dur, cap, min(cap, int(cap * load + rng.randint(-5, 5))))


def _make_groups(
    rng: random.Random, n_passengers: int, disrupted: Flight, size_fn=None, prefix: str = "PNR"
) -> dict[str, PassengerGroup]:
    """Synthetic passenger groups (PNRs) booked on the disrupted flight."""
    size_fn = size_fn or (lambda: rng.choices([1, 2, 3, 4], weights=[60, 25, 8, 7])[0])
    groups: dict[str, PassengerGroup] = {}
    remaining = n_passengers
    i = 0
    while remaining > 0:
        i += 1
        size = min(remaining, size_fn())
        if i == 1 and remaining >= 5:
            size = 5  # the demo family of five
        remaining -= size
        groups[f"{prefix}{i:04d}"] = PassengerGroup(
            pnr=f"{prefix}{i:04d}",
            size=size,
            origin=disrupted.origin,
            dest=disrupted.dest,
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
    return groups


PREFERENCE_PROFILES = ("mixed", "strict", "flexible", "direct_pref")
STRICT_DEADLINE_MINUTES = 360  # strict profile: arrive at most 6 h after the original arrival
DIRECT_ONLY_SHARE = 0.2  # direct_pref profile: share of groups that accept direct flights only


def direct_only_groups(sc: Scenario) -> set[str]:
    """Groups that want direct flights only under the direct_pref profile: DIRECT_ONLY_SHARE of the groups, plus
    every group whose delay cost is in the top quartile (business travellers). Uses its own random stream, so
    every other generated attribute stays the same."""
    rng = random.Random(sc.seed * 7919 + 13)
    pnrs = sorted(sc.groups)
    drawn = {p for p in pnrs if rng.random() < DIRECT_ONLY_SHARE}
    costs = sorted(g.delay_cost_per_min for g in sc.groups.values())
    if not costs:
        return drawn
    top_quartile = costs[(3 * len(costs)) // 4]
    return drawn | {p for p in pnrs if sc.groups[p].delay_cost_per_min >= top_quartile}


def apply_preferences(sc: Scenario, profile: str = "mixed") -> Scenario:
    """Make every passenger group stricter or more flexible, in place (proposal 5.3: strict vs flexible).

    * mixed: the generated mix (about 15% with a deadline, 60% accept an overnight arrival). Unchanged.
    * strict: every group must arrive within STRICT_DEADLINE_MINUTES (or its own earlier deadline), nobody
      accepts an overnight arrival, every family stays together, and every group accepts direct flights only.
    * flexible: no deadlines, everyone accepts an overnight arrival.
    * direct_pref: the generated mix, but some groups accept direct flights only (see direct_only_groups).

    Only direct_pref draws random numbers, from its own stream, so flights, sizes and everything else stay
    exactly as generated.
    """
    if profile not in PREFERENCE_PROFILES:
        raise ValueError(f"unknown preference profile {profile!r}; use one of {PREFERENCE_PROFILES}")
    if profile == "mixed":
        return sc
    if profile == "direct_pref":
        for pnr in direct_only_groups(sc):
            sc.groups[pnr].max_connections = 0
        sc.meta["preferences"] = profile
        return sc
    for g in sc.groups.values():
        if profile == "strict":
            latest = g.scheduled_arrival + STRICT_DEADLINE_MINUTES
            g.deadline = latest if g.deadline is None else min(g.deadline, latest)
            g.overnight_ok = False
            g.keep_together = g.size > 1
            g.max_connections = 0  # a strict passenger with a deadline wants no change of plane
        else:
            g.deadline = None
            g.overnight_ok = True
    sc.meta["preferences"] = profile
    return sc


def add_hub_disruption(sc: Scenario, cancellations: int, n_passengers: int) -> Scenario:
    """Turn a single cancellation into a hub-wide one, in place: weather closes the route for a while, so the
    first morning nonstop of each other carrier (after the disrupted flight) is cancelled at the same time, up
    to `cancellations` flights in total. Each cancelled flight is full and gets its own `n_passengers`
    passengers. Several carriers' passengers now compete for the same partner seats at once.

    A separate random stream is used, so the base scenario stays exactly as generated."""
    if cancellations <= 1:
        return sc
    rng = random.Random(sc.seed * 104729 + 7)
    first = sc.flights[sc.disrupted_flight]
    taken = {first.carrier}
    direct = sorted(
        (f for f in sc.flights.values() if (f.origin, f.dest) == (first.origin, first.dest) and f.dep >= first.dep and f is not first),
        key=lambda f: (f.dep, f.flight_id),
    )
    for f in direct:
        if len(sc.extra_disrupted) + 1 >= cancellations:
            break
        if f.carrier in taken and len(taken) < len(sc.airline_costs):
            continue  # one flight per carrier first; a second one of a carrier only when all carriers are hit
        taken.add(f.carrier)
        f.booked = f.capacity
        sc.extra_disrupted.append(f.flight_id)
        sc.groups.update(_make_groups(rng, n_passengers, f, prefix=f"P{f.flight_id}-"))
    sc.meta["hub_cancellations"] = 1 + len(sc.extra_disrupted)
    return sc


DAY_MINUTES = 24 * 60
NEXT_DAY_SUFFIX = "D2"


def add_next_day_schedule(sc: Scenario, load: float = 0.8) -> Scenario:
    """Open tomorrow's flights to the exchange, in place: every flight of today's schedule is copied with its
    times shifted by one day and the id `f"{fid}D2"`. Same carrier, route and capacity; the seats already sold
    on each copy are drawn at `load` from a separate random stream, so the base scenario stays exactly as
    generated. Used only in weather mode (see simulation.RunOptions.weather_cancel_share)."""
    rng = random.Random(sc.seed * 15485863 + 2)
    for fid in sorted(sc.flights):
        f = sc.flights[fid]
        if f.dep >= DAY_MINUTES or fid.endswith(NEXT_DAY_SUFFIX):
            continue  # already a next-day flight
        copy = _flight(f"{fid}{NEXT_DAY_SUFFIX}", f.carrier, f.origin, f.dest, f.dep + DAY_MINUTES, f.arr - f.dep, f.capacity, load, rng)
        sc.flights[copy.flight_id] = copy
    sc.meta["next_day_schedule"] = True
    return sc


def add_weather_cancellations(
    sc: Scenario, share: float, window: tuple[int, int], n_passengers: int, next_day_load: float = 0.8
) -> Scenario:
    """Unexpected weather at the origin hub, in place: tomorrow's flights are opened (add_next_day_schedule), then
    `share` of today's departures from the hub in `window` (minutes) are cancelled, the disrupted flight among
    them. Each cancelled nonstop to the destination is full and gets its own `n_passengers` passengers; cancelled
    one-stop legs only remove capacity. The cancelled flights go to `sc.extra_disrupted`.

    The choice uses a separate random stream, so the base scenario stays exactly as generated."""
    if share <= 0:
        return sc
    add_next_day_schedule(sc, next_day_load)
    rng = random.Random(sc.seed * 104723 + 11)
    first = sc.flights[sc.disrupted_flight]
    lo, hi = window
    hit = sorted(
        fid
        for fid, f in sc.flights.items()
        if f.origin == first.origin and lo <= f.dep <= hi and f.dep < DAY_MINUTES and not f.cancelled
    )
    total = len(hit) + (first.flight_id not in hit)
    others = [fid for fid in hit if fid != first.flight_id and fid not in sc.extra_disrupted]
    rng.shuffle(others)
    n_cancel = max(0, min(len(others), round(min(1.0, share) * total) - 1 - len(sc.extra_disrupted)))
    added = 0
    for fid in sorted(others[:n_cancel]):
        f = sc.flights[fid]
        sc.extra_disrupted.append(fid)
        if (f.origin, f.dest) == (first.origin, first.dest):
            f.booked = f.capacity
            groups = _make_groups(rng, n_passengers, f, prefix=f"W{fid}-")
            sc.groups.update(groups)
            added += sum(g.size for g in groups.values())
    sc.meta["weather"] = {
        "cancel_share": share,
        "window": [lo, hi],
        "hub": first.origin,
        "departures_in_window": total,
        "flights_cancelled": 1 + len(sc.extra_disrupted),
        "passengers_added": added,
    }
    return sc


def generate_scenario(
    seed: int = 42,
    n_passengers: int = 90,
    high_load: bool = False,
    source: str = "synthetic",
    hub_cancellations: int = 1,
    **bts,
) -> Scenario:
    """Build a scenario. `source="bts"` uses real flights (extra keywords go to `generate_bts_scenario`).
    `hub_cancellations` > 1 cancels that many flights of different carriers at once (add_hub_disruption)."""
    if hub_cancellations > 1:
        sc = generate_scenario(seed, n_passengers, high_load, source, **bts)
        return add_hub_disruption(sc, hub_cancellations, n_passengers)
    if source == "bts":
        return generate_bts_scenario(seed, n_passengers, high_load, **bts)
    if source != "synthetic":
        raise ValueError(f"unknown data source {source!r}")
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

    groups = _make_groups(rng, n_passengers, disrupted)

    airline_costs = {c: {"base_transfer_price": rng.uniform(150, 350), "reserve_seats": rng.randint(0, 4)} for c in CARRIERS}
    return Scenario(
        seed=seed,
        flights={f.flight_id: f for f in flights},
        groups=groups,
        disrupted_flight=disrupted.flight_id,
        airline_costs=airline_costs,
    )


# ---------------------------------------------------------------------------- real BTS flights


def _party_sizes(rng: random.Random, dist: dict | None):
    """A function drawing party sizes from the O&D Survey distribution (capped at 6), or None for the synthetic one."""
    share = {int(k): v for k, v in (dist or {}).get("party_size_share", {}).items() if int(k) <= 6}
    if not share:
        return None
    sizes = sorted(share)
    weights = [share[k] for k in sizes]
    return lambda: rng.choices(sizes, weights=weights)[0]


def generate_bts_scenario(
    seed: int = 42,
    n_passengers: int = 90,
    high_load: bool = False,
    bts_path=None,
    db1b_path=None,
    date: str | None = None,
    origin: str = "ORD",
    dest: str = "SFO",
    n_carriers: int = 3,
    n_hubs: int = 3,
) -> Scenario:
    """A scenario on one real operating day of BTS On-Time Performance flights.

    * Network: the nonstop flights origin -> dest, plus one-stop options through the `n_hubs` airports with
      the most connecting flights, for the `n_carriers` busiest carriers on the route. Times are put on the
      origin's local timeline using offsets measured from the data.
    * The disrupted flight is one of the carriers' real morning nonstops, chosen by the seed.
    * Party sizes come from the DB1B Market sample when it is available, and each carrier's base transfer
      price is 60% of its median fare on the market (clipped to $100 to $450); otherwise both are synthetic.
    Seats are not in BTS: capacity follows stage length and the load is synthetic, as in the toy network.
    """
    rng = random.Random(seed)
    day = loaders.read_bts_day(bts_path or BTS_PATH, date or BTS_DATE)
    flight_date = str(day["FlightDate"].iloc[0])
    offsets = loaders.timeline_offsets(day, origin)
    direct = day[(day["Origin"] == origin) & (day["Dest"] == dest)]
    if direct.empty:
        raise ValueError(f"no {origin}-{dest} flights on {flight_date}")
    counts = direct["Reporting_Airline"].value_counts()
    carriers = sorted(counts.sort_index().sort_values(ascending=False, kind="stable").index[:n_carriers])

    out = day[(day["Origin"] == origin) & day["Reporting_Airline"].isin(carriers) & day["Dest"].isin(offsets)]
    into = day[(day["Dest"] == dest) & day["Reporting_Airline"].isin(carriers)]
    legs_out = out["Dest"].value_counts()
    legs_in = into["Origin"].value_counts()
    miles_out = out.groupby("Dest")["Distance"].median()
    miles_in = into.groupby("Origin")["Distance"].median()
    nonstop_miles = float(direct["Distance"].median())
    hub_score = {  # only hubs that are a sensible detour (at most 30% longer than flying nonstop)
        h: min(legs_out[h], legs_in[h])
        for h in legs_out.index
        if h in legs_in.index and h not in (origin, dest) and miles_out[h] + miles_in[h] <= MAX_DETOUR * nonstop_miles
    }
    hubs = [h for h, _ in sorted(hub_score.items(), key=lambda kv: (-kv[1], kv[0]))[:n_hubs]]

    keep = {(origin, dest)} | {(origin, h) for h in hubs} | {(h, dest) for h in hubs}
    on_network = pd.MultiIndex.from_frame(day[["Origin", "Dest"]]).isin(list(keep))
    network = day[day["Reporting_Airline"].isin(carriers) & on_network]
    flights = loaders.flights_on_timeline(network, offsets, set(carriers))

    morning = [f for f in flights if (f.origin, f.dest) == (origin, dest) and 5 * 60 <= f.dep <= 13 * 60]
    pool = sorted(morning or [f for f in flights if (f.origin, f.dest) == (origin, dest)], key=lambda f: f.flight_id)
    disrupted = rng.choice(pool)

    load = 0.95 if high_load else 0.82
    for f in flights:
        f.booked = f.capacity if f is disrupted else min(f.capacity, int(f.capacity * load + rng.randint(-5, 5)))

    dist = None
    try:
        dist = loaders.load_od_distributions(db1b_path or DB1B_PATH, origin, dest)
    except FileNotFoundError:
        pass  # the Survey is optional: party sizes and prices fall back to the synthetic ones
    groups = _make_groups(rng, n_passengers, disrupted, _party_sizes(rng, dist))

    airline_costs = {}
    for c in carriers:
        fare = (dist or {}).get("carriers", {}).get(c, {}).get("median_fare")
        price = min(450.0, max(100.0, 0.6 * fare)) if fare else rng.uniform(150, 350)
        airline_costs[c] = {"base_transfer_price": price, "reserve_seats": rng.randint(0, 4)}

    interline: dict[tuple[str, str], str] = {}
    for i, a in enumerate(carriers):
        for b in carriers[i + 1 :]:
            kind = rng.choices(["full", "economy", "none"], weights=[3, 4, 3])[0]
            interline[(a, b)] = interline[(b, a)] = kind
    partners = [c for c in carriers if c != disrupted.carrier]
    if partners and all(interline[(disrupted.carrier, c)] == "none" for c in partners):
        interline[(disrupted.carrier, partners[0])] = interline[(partners[0], disrupted.carrier)] = "full"

    return Scenario(
        seed=seed,
        flights={f.flight_id: f for f in flights},
        groups=groups,
        disrupted_flight=disrupted.flight_id,
        interline=interline,
        min_connection={a: MIN_CONNECTION_MINUTES.get(a, 50) for a in [origin, dest, *hubs]},
        airline_costs=airline_costs,
        meta={
            "source": "bts",
            "date": flight_date,
            "origin": origin,
            "dest": dest,
            "carriers": carriers,
            "hubs": hubs,
            "flights": len(flights),
            "party_sizes_from_db1b": bool(dist),
        },
    )

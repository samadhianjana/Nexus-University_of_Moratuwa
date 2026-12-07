"""Run-level metrics. All reported numbers come from stored runs, never edited by hand.

Every method (the federated system, its ablations and the baselines) is scored by `compute_metrics`, so the
numbers are comparable. Passenger counts are per passenger, not per group: a family of four counts four times.

The keys are a shared contract (see docs/RESPONSIBILITIES.md); tests/test_metrics.py pins them.
"""

from __future__ import annotations

import numpy as np

from ..agents.passenger import ASSISTED_MIN_CONNECTION
from ..models import Assignment, Flight, PassengerGroup
from ..objective import class_fairness
from ..routing import TRANSIT, route_profile

DAY_MINUTES = 24 * 60  # times are minutes from midnight of the disrupted day: tomorrow starts at 1440
LONG_DELAY_MINUTES = 180  # 3 h: the delay at which EU261 care and compensation questions start
ASSISTED_MAX_LEGS = 2  # an assisted traveller may make at most one connection


def gini(values: list[float]) -> float:
    x = np.sort(np.asarray(values, dtype=float))
    if x.size == 0 or x.sum() == 0:
        return 0.0
    n = x.size
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


def accessibility_breaches(group: PassengerGroup, flight_ids: list[str], flights: dict[str, Flight] | None) -> list[str]:
    """Why an itinerary is unsuitable for an assisted traveller ([] if it is suitable or the group is not assisted).

    The rules are the passenger agent's (agents/passenger.py): at most one connection, and at least
    ASSISTED_MIN_CONNECTION minutes for each one. Connection times need the flights; without them only the number
    of connections is checked.
    """
    if not group.accessibility:
        return []
    out = []
    if len(flight_ids) > ASSISTED_MAX_LEGS:
        out.append(f"{len(flight_ids) - 1} connections")
    if flights is not None:
        legs = [flights.get(fid) for fid in flight_ids]
        if all(f is not None for f in legs):
            short = [b.dep - a.arr for a, b in zip(legs, legs[1:]) if b.dep - a.arr < ASSISTED_MIN_CONNECTION]
            if short:
                out.append(f"{min(short)} min connection")
    return out


def compute_metrics(
    groups: dict[str, PassengerGroup],
    assignments: dict[str, Assignment],
    violations: list,
    messages: int,
    flights: dict[str, Flight] | None = None,
    min_connection: dict[str, int] | None = None,
    recovery_flights: set[str] | None = None,
) -> dict:
    """Metrics for one finished plan.

    `flights` is optional; with it, assisted connections are also checked for their length (see
    `accessibility_breaches`), and tight connections are counted (see routing.py), using the hubs'
    `min_connection` times (60 min where none is given), and passengers whose new trip starts tomorrow are
    counted (`passengers_next_day`).
    `recovery_flights`: flights airlines added once the weather cleared (`passengers_recovery_flight`).
    """
    total_pax = sum(g.size for g in groups.values())
    by_status: dict[str, int] = {}
    delays: list[float] = []
    cost = 0.0
    connections = 0
    accessibility = 0
    long_delays = 0
    splits = 0
    direct = transit = tight = 0
    mct = (lambda airport: (min_connection or {}).get(airport, 60)) if flights is not None else None
    next_day = 0
    on_recovery = 0
    recovery_flights = recovery_flights or set()
    for pnr, g in groups.items():
        a = assignments.get(pnr)
        status = a.status if a else "stranded"
        by_status[status] = by_status.get(status, 0) + g.size
        if a and a.status == "rebooked" and a.itinerary:
            pieces = a.pieces(g.size)  # one piece, or one per part of a split group
            splits += len(pieces) > 1
            for it, n in pieces:
                delay = max(0, it.arrival - g.scheduled_arrival) if a.parts else a.delay_minutes
                delays += [delay] * n
                cost += it.price * n
                connections += (len(it.flight_ids) - 1) * n
                route = route_profile(it.flight_ids, flights or {}, mct)
                if route["type"] == TRANSIT:
                    transit += n
                    tight += n if route["tight_connection"] else 0
                else:
                    direct += n
                if delay >= LONG_DELAY_MINUTES:
                    long_delays += n
                if accessibility_breaches(g, it.flight_ids, flights):
                    accessibility += n
                if recovery_flights.intersection(it.flight_ids):
                    on_recovery += n
                elif flights is not None and it.flight_ids and flights[it.flight_ids[0]].dep >= DAY_MINUTES:
                    next_day += n

    recovered = by_status.get("rebooked", 0) + by_status.get("refund", 0)
    d = np.asarray(delays) if delays else np.zeros(1)
    fairness = class_fairness(groups, assignments)
    return {
        "passengers_total": total_pax,
        "passengers_recovered": recovered,
        "recovered_pct": round(100 * recovered / max(1, total_pax), 2),
        "passengers_rebooked": by_status.get("rebooked", 0),
        "passengers_refund": by_status.get("refund", 0),
        "passengers_pending_approval": by_status.get("pending_approval", 0),
        "passengers_stranded": by_status.get("stranded", 0),
        "passengers_delayed_3h_plus": long_delays,
        "mean_delay_minutes": round(float(d.mean()), 1),
        "median_delay_minutes": round(float(np.median(d)), 1),
        "p95_delay_minutes": round(float(np.percentile(d, 95)), 1),
        "total_delay_minutes": float(d.sum()),
        "total_cost": round(cost, 2),
        "connections": connections,
        # Rebooked passengers on a direct flight or a one-stop (transit) itinerary, the direct share of them, and
        # those whose change of plane is within 30 min of the hub's minimum connection time (legal, but at risk if
        # the first flight is late). A split group's parts count by their own size.
        "passengers_direct": direct,
        "passengers_one_stop": transit,
        "direct_share_pct": round(100 * direct / (direct + transit), 2) if direct + transit else 0.0,
        "passengers_tight_connection": tight,
        "delay_gini": round(gini(delays), 4),
        # Largest gap between priority classes (e.g. elite vs standard): mean delay in minutes, with stranded
        # passengers counted at the run's worst delay, and share stranded (0 to 1). See objective.class_fairness.
        "class_delay_gap": fairness["delay_gap"],
        "class_stranded_gap": fairness["stranded_gap"],
        # Groups split across itineraries (only with their consent and the controller's approval)
        "groups_split": splits,
        "accessibility_violations": accessibility,  # assisted passengers on an itinerary unsuitable for them
        "hard_constraint_violations": len(violations),
        "messages_exchanged": messages,
        # No seat yet after mass cancellations (weather mode): waiting for new capacity; not recovered
        "passengers_waitlisted": by_status.get("waitlisted", 0),
        # Rebooked passengers whose new trip departs tomorrow (needs `flights`), and those on a recovery flight
        "passengers_next_day": next_day,
        "passengers_recovery_flight": on_recovery,
    }

"""Run-level metrics. All reported numbers come from stored runs, never edited by hand."""

from __future__ import annotations

import numpy as np

from ..models import Assignment, PassengerGroup


def gini(values: list[float]) -> float:
    x = np.sort(np.asarray(values, dtype=float))
    if x.size == 0 or x.sum() == 0:
        return 0.0
    n = x.size
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


def compute_metrics(
    groups: dict[str, PassengerGroup],
    assignments: dict[str, Assignment],
    violations: list,
    messages: int,
) -> dict:
    total_pax = sum(g.size for g in groups.values())
    by_status: dict[str, int] = {}
    delays: list[float] = []
    cost = 0.0
    connections = 0
    for pnr, g in groups.items():
        a = assignments.get(pnr)
        status = a.status if a else "stranded"
        by_status[status] = by_status.get(status, 0) + g.size
        if a and a.status == "rebooked" and a.itinerary:
            delays += [a.delay_minutes] * g.size
            cost += a.itinerary.price * g.size
            connections += (len(a.itinerary.flight_ids) - 1) * g.size

    recovered = by_status.get("rebooked", 0) + by_status.get("refund", 0)
    d = np.asarray(delays) if delays else np.zeros(1)
    return {
        "passengers_total": total_pax,
        "passengers_recovered": recovered,
        "recovered_pct": round(100 * recovered / max(1, total_pax), 2),
        "passengers_rebooked": by_status.get("rebooked", 0),
        "passengers_refund": by_status.get("refund", 0),
        "passengers_pending_approval": by_status.get("pending_approval", 0),
        "passengers_stranded": by_status.get("stranded", 0),
        "mean_delay_minutes": round(float(d.mean()), 1),
        "median_delay_minutes": round(float(np.median(d)), 1),
        "p95_delay_minutes": round(float(np.percentile(d, 95)), 1),
        "total_delay_minutes": float(d.sum()),
        "total_cost": round(cost, 2),
        "connections": connections,
        "delay_gini": round(gini(delays), 4),
        "groups_split": 0,  # TODO: count once split itineraries are allowed
        "accessibility_violations": 0,  # TODO
        "hard_constraint_violations": len(violations),
        "messages_exchanged": messages,
    }

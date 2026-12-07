"""Objective J(R) used to rank candidate plans and to report run-level scores.

J(R) = l1*N_stranded + l2*sum(Delay) + l3*Cost + l4*Fairness + l5*GroupSplit + l6*ConnRisk

Fairness has two parts: inequality of delay across all passengers (the Gini in the metrics),
and the gap between priority classes (elite vs standard). The class gap guards against a plan
that looks fair overall but systematically serves one class first.
"""

from __future__ import annotations

from collections import defaultdict

from .config import ObjectiveWeights
from .models import Assignment, Itinerary, PassengerGroup

ASSISTED_CONNECTION_RISK = 2.0  # an assisted transfer is twice as likely to go wrong


def itinerary_cost(group: PassengerGroup, it: Itinerary, w: ObjectiveWeights) -> float:
    """Contribution of one rebooking to J(R). Lower is better."""
    delay = max(0, it.arrival - group.scheduled_arrival)
    # a tight change of plane (little slack if the first flight is late) counts as one more connection
    risky = len(it.flight_ids) - 1 + it.tight_connections
    connection_risk = risky * (ASSISTED_CONNECTION_RISK if group.accessibility else 1.0)
    return (
        w.delay * delay * group.size
        + w.cost * it.price * group.size
        + w.connection_risk * connection_risk
    )


def class_fairness(groups: dict[str, PassengerGroup], assignments: dict[str, Assignment]) -> dict:
    """Outcome by priority class, per passenger (a group of 3 counts 3 times).

    Stranded passengers count with the worst delay seen in the run, so stranding cannot make
    a class look better. Returns per-class mean delay and stranded share, the largest gap in
    mean delay between classes, that gap relative to the overall mean (0 = equal), and the
    largest gap in stranded share.
    """
    worst = max((a.delay_minutes for a in assignments.values() if a.status == "rebooked"), default=0)
    totals: dict[str, dict[str, float]] = defaultdict(lambda: {"passengers": 0, "delay": 0.0, "stranded": 0})
    for pnr, g in groups.items():
        a = assignments.get(pnr)
        if a is None or a.status == "refund":
            continue  # refunds chose not to travel
        t = totals[g.priority_class]
        t["passengers"] += g.size
        if a.status in ("stranded", "waitlisted"):  # a waitlisted passenger has no seat yet either
            t["stranded"] += g.size
            t["delay"] += worst * g.size
        else:
            t["delay"] += a.delay_minutes * g.size
    by_class = {
        c: {
            "passengers": int(t["passengers"]),
            "mean_delay": round(t["delay"] / t["passengers"], 2),
            "stranded_share": round(t["stranded"] / t["passengers"], 4),
        }
        for c, t in sorted(totals.items())
        if t["passengers"]
    }
    if len(by_class) < 2:
        return {"by_class": by_class, "delay_gap": 0.0, "relative_delay_gap": 0.0, "stranded_gap": 0.0}
    means = [v["mean_delay"] for v in by_class.values()]
    shares = [v["stranded_share"] for v in by_class.values()]
    passengers = sum(v["passengers"] for v in by_class.values())
    overall = sum(v["mean_delay"] * v["passengers"] for v in by_class.values()) / passengers
    gap = max(means) - min(means)
    return {
        "by_class": by_class,
        "delay_gap": round(gap, 2),
        "relative_delay_gap": round(gap / overall, 4) if overall > 0 else 0.0,
        "stranded_gap": round(max(shares) - min(shares), 4),
    }


def fairness_penalty(metrics: dict, fairness: dict | None = None) -> float:
    """Fairness term of J(R): delay Gini plus the relative class gaps, each in [0, 1]."""
    penalty = metrics.get("delay_gini", 0.0)
    if fairness:
        penalty += fairness.get("relative_delay_gap", 0.0) + fairness.get("stranded_gap", 0.0)
    return penalty


def plan_objective(
    metrics: dict,
    w: ObjectiveWeights,
    groups: dict[str, PassengerGroup] | None = None,
    assignments: dict[str, Assignment] | None = None,
) -> float:
    """J(R) over a whole plan, from the metrics computed in evaluation.metrics.

    Pass `groups` and `assignments` to include the priority-class gap in the fairness term.
    """
    fairness = class_fairness(groups, assignments) if groups is not None and assignments is not None else None
    return (
        w.stranded * metrics.get("passengers_stranded", 0)
        + w.delay * metrics.get("total_delay_minutes", 0)
        + w.cost * metrics.get("total_cost", 0.0)
        + w.fairness * fairness_penalty(metrics, fairness)
        + w.group_split * metrics.get("groups_split", 0)
        + w.connection_risk * metrics.get("connections", 0)
    )

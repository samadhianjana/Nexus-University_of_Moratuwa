"""Objective J(R) used to rank candidate plans and to report run-level scores."""

from __future__ import annotations

from .config import ObjectiveWeights
from .models import Itinerary, PassengerGroup


def itinerary_cost(group: PassengerGroup, it: Itinerary, w: ObjectiveWeights) -> float:
    """Contribution of one rebooking to J(R). Lower is better."""
    delay = max(0, it.arrival - group.scheduled_arrival)
    connection_risk = len(it.flight_ids) - 1
    return (
        w.delay * delay * group.size
        + w.cost * it.price * group.size
        + w.connection_risk * connection_risk
    )


def plan_objective(metrics: dict, w: ObjectiveWeights) -> float:
    """J(R) over a whole plan, from the metrics computed in evaluation.metrics."""
    return (
        w.stranded * metrics.get("passengers_stranded", 0)
        + w.delay * metrics.get("total_delay_minutes", 0)
        + w.cost * metrics.get("total_cost", 0.0)
        + w.fairness * metrics.get("delay_gini", 0.0)
        + w.group_split * metrics.get("groups_split", 0)
        + w.connection_risk * metrics.get("connections", 0)
    )

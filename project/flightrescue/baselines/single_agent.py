"""Single-agent baseline: one planner that sees all sellable inventory and plans alone, with no negotiation.

It calls the same tools the federated system uses (the flight graph, the constraint rules, the
objective J(R)) but decides everything itself: it takes the groups in priority order and gives each the
itinerary with the lowest J(R) that still has seats. It never asks an airline, never holds seats and
never revisits a decision, so it shows what centralised planning achieves without the federation.

This version is deterministic and uses no language model. Swapping the greedy choice for an LLM that
calls these tools would only change `choose`; any model used must then be listed in
docs/PROJECT_DETAILS.md, with its key read from the environment.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..config import ObjectiveWeights
from ..data.generator import Scenario
from ..models import Assignment, Itinerary, PassengerGroup
from ..objective import itinerary_cost
from .common import Planner, sellable_seats


def priority_key(g: PassengerGroup):
    """Assisted groups first, then groups with a deadline, then larger groups (the coordinator's default)."""
    return (not g.accessibility, g.deadline is None, -g.size, g.pnr)


def choose(group: PassengerGroup, options: list[Itinerary], free: dict[str, int], weights: ObjectiveWeights) -> Itinerary | None:
    """The tool-using decision: lowest J(R) among the options that still have seats."""
    fits = [it for it in options if all(free[f] >= group.size for f in it.flight_ids)]
    return min(fits, key=lambda it: (itinerary_cost(group, it, weights), it.arrival, it.flight_ids), default=None)


def plan(
    sc: Scenario,
    planner: Planner,
    free: dict[str, int],
    pnrs: Iterable[str] | None = None,
    weights: ObjectiveWeights | None = None,
) -> dict[str, Assignment]:
    """Assignments for `pnrs` (default: every group) on the seats in `free`, which is not changed."""
    w = weights or ObjectiveWeights()
    free = dict(free)
    assignments: dict[str, Assignment] = {}
    for g in sorted((sc.groups[p] for p in (sc.groups if pnrs is None else pnrs)), key=priority_key):
        if g.prefers_refund:
            assignments[g.pnr] = Assignment(g.pnr, "refund")
            continue
        it = choose(g, planner.options(g), free, w)
        if it is None:
            assignments[g.pnr] = Assignment(g.pnr, "stranded")
            continue
        for f in it.flight_ids:
            free[f] -= g.size
        assignments[g.pnr] = planner.rebooked(g, it)
    return assignments


def solve(sc: Scenario, weights: ObjectiveWeights | None = None) -> dict:
    planner = Planner(sc)
    return planner.metrics(plan(sc, planner, sellable_seats(sc), weights=weights))

"""Full-information oracle: a global CP-SAT model over every seat and passenger group.

It sees the complete true inventory (no airline keeps a reserve back, nothing is private), so it is an
upper bound on what any method can achieve on the same scenario.

    x[p, i] in {0, 1}   group p takes itinerary i
    s[p]    in {0, 1}   group p is left stranded
    sum_i x[p, i] + s[p] = 1
    sum over p, i using flight f of size_p * x[p, i] <= free seats on f
    minimise  stranded * size * s[p]  +  plan_cost(p, i) * x[p, i]      (the linear terms of J(R))

Groups that asked for a refund get one. The fairness and group-split terms of J(R) are not linear in the
choice, so they are not in the model.
"""

from __future__ import annotations

from collections.abc import Iterable

from ortools.sat.python import cp_model

from ..config import ObjectiveWeights
from ..data.generator import Scenario
from ..models import Assignment, Itinerary
from .common import Planner, free_seats

SCALE = 100  # CP-SAT works on integers


def plan_cost(group, it: Itinerary, w: ObjectiveWeights) -> float:
    """The linear terms of J(R) for one rebooked group, exactly as `plan_objective` adds them up over a run:
    delay, cost and connections, each counted per passenger."""
    delay = max(0, it.arrival - group.scheduled_arrival)
    return group.size * (w.delay * delay + w.cost * it.price + w.connection_risk * (len(it.flight_ids) - 1))


def plan(
    sc: Scenario,
    planner: Planner | None = None,
    free: dict[str, int] | None = None,
    time_limit_s: float = 10.0,
    weights: ObjectiveWeights | None = None,
    visible=lambda flight: True,
    pnrs: Iterable[str] | None = None,
) -> tuple[dict[str, Assignment], str]:
    """Return (assignments, solver status). `free` and `visible` let a caller give the model a
    different (stale or partial) view of the inventory; by default it sees the truth. `pnrs` limits the
    plan to some groups (for replanning after a disruption); by default every group is planned."""
    w = weights or ObjectiveWeights()
    planner = planner or Planner(sc)
    free = free if free is not None else free_seats(sc)
    assignments: dict[str, Assignment] = {}
    left = dict(free)  # seats the greedy starting plan has not used yet
    greedy: dict[str, Itinerary | None] = {}

    m = cp_model.CpModel()
    choices: dict[str, list[tuple[Itinerary, cp_model.IntVar]]] = {}
    stranded: dict[str, cp_model.IntVar] = {}
    terms = []
    load: dict[str, list[tuple[int, cp_model.IntVar]]] = {}
    for pnr in sorted(sc.groups if pnrs is None else pnrs):
        g = sc.groups[pnr]
        if g.prefers_refund:
            assignments[pnr] = Assignment(pnr, "refund")
            continue
        opts = [it for it in planner.options(g) if all(visible(sc.flights[f]) for f in it.flight_ids)]
        s = m.NewBoolVar(f"s_{pnr}")
        stranded[pnr] = s
        terms.append(round(w.stranded * g.size * SCALE) * s)
        vars_ = []
        for k, it in enumerate(opts):
            x = m.NewBoolVar(f"x_{pnr}_{k}")
            vars_.append((it, x))
            terms.append(round(plan_cost(g, it, w) * SCALE) * x)
            for fid in it.flight_ids:
                load.setdefault(fid, []).append((g.size, x))
        choices[pnr] = vars_
        m.Add(sum(x for _, x in vars_) + s == 1)
        # Starting plan: first come, first served on the earliest itinerary that fits. It gives the
        # solver a feasible solution to improve, so a short time limit can never return nothing.
        hint = next((k for k, (it, _) in enumerate(vars_) if all(left.get(f, 0) >= g.size for f in it.flight_ids)), None)
        greedy[pnr] = vars_[hint][0] if hint is not None else None
        if hint is not None:
            for f in vars_[hint][0].flight_ids:
                left[f] -= g.size
        for k, (_, x) in enumerate(vars_):
            m.AddHint(x, 1 if k == hint else 0)
        m.AddHint(s, 1 if hint is None else 0)
    for fid, users in load.items():
        m.Add(sum(size * x for size, x in users) <= max(0, free.get(fid, 0)))
    m.Minimize(sum(terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_search_workers = 1  # repeatable
    solver.parameters.random_seed = sc.seed
    status = solver.Solve(m)
    name = solver.StatusName(status)
    feasible = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    for pnr, vars_ in choices.items():
        g = sc.groups[pnr]
        if feasible:
            pick = next((it for it, x in vars_ if solver.Value(x)), None)
        else:
            pick = greedy[pnr]  # no solution in time: fall back to the starting plan, never to "everyone stranded"
        assignments[pnr] = planner.rebooked(g, pick) if pick else Assignment(pnr, "stranded")
    return assignments, name


def solve(sc: Scenario, time_limit_s: float = 10.0) -> dict:
    planner = Planner(sc)
    assignments, _ = plan(sc, planner, time_limit_s=time_limit_s)
    return planner.metrics(assignments)

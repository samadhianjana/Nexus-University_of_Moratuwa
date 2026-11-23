"""Full-information oracle: a global MILP / min-cost-flow over every seat and passenger (upper bound).

TODO: build with OR-Tools CP-SAT:
- x[p, i] in {0,1}: group p takes itinerary i
- sum_i x[p, i] + s[p] = 1   (s[p] = stranded)
- sum_{p,i: f in i} size_p * x[p, i] <= free_f   for each flight f
- minimise J(R) with the same weights as the federated system
"""

from __future__ import annotations

from ..data.generator import Scenario


def solve(sc: Scenario, time_limit_s: float = 30.0) -> dict:
    raise NotImplementedError("Global oracle not implemented yet")

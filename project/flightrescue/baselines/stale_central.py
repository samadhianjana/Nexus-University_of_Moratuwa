"""Central optimiser with stale or partial data (realistic centralised comparison).

TODO: run the oracle on a snapshot taken `staleness_minutes` earlier or with a fraction of
partner inventory hidden, then replay the plan against the true state and count failures.
"""

from __future__ import annotations

from ..data.generator import Scenario


def solve(sc: Scenario, staleness_minutes: int = 10, hidden_fraction: float = 0.3) -> dict:
    raise NotImplementedError("Stale-data central optimiser not implemented yet")
